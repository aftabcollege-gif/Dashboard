from datetime import datetime, timezone
import io
import secrets
import time
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.api.deps import enforce_permission, enforce_scoped_rate_limit, get_client_ip, get_current_user
from app.config import settings
from app.core.audit import record_audit
from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.core.rls_cls import (
    DataSecurityContext,
    apply_cls_and_masking,
    build_data_security_context,
    build_public_data_security_context,
    build_security_cte_sql,
    inspect_dataset_public_safety,
)
from app.core.sql_guard import extract_ast_column_references, validate_readonly_sql_ast
from app.core.tenant import (
    get_dashboard_for_org,
    get_dataset_for_org,
    get_default_workspace_for_org,
    get_page_for_org,
    get_theme_for_org,
    get_widget_for_org,
    get_workspace_for_org,
    list_org_allowed_dataset_tables,
)
from app.database import get_db
from app.engines.bpmn_analytics import (
    _saved_dataset_mapping_to_bpmn_cfg,
    execute_bpmn_step_drill,
    execute_bpmn_widget_sql,
    resolve_effective_bpmn_config,
    validate_bpmn_mapping_for_widget,
)
from app.engines.bottleneck_rules import load_active_bottleneck_rule
from app.engines.drill_engine import resolve_drill_state
from app.engines.export_engine import export_to_excel_bytes
from app.engines.query_engine import build_visual_query_sql, execute_dataset_sql
from app.engines.table_engine import execute_enterprise_table_query
from app.engines.warehouse import warehouse
from app.models.intelligence import BpmnLayoutConfig, ProcessDatasetMapping
from app.models.process_bpm import ProcessDefinition, ProcessVersion
from app.models.dashboard import (
    Dashboard,
    DashboardComment,
    DashboardFilter,
    DashboardLayout,
    DashboardPage,
    DashboardState,
    DashboardTheme,
    DashboardVersion,
    NamedDashboardLayout,
    Widget,
    WidgetConfig,
    WidgetDrillRule,
    WidgetFilter,
    WidgetQuery,
    Workspace,
)
from app.models.data import DataLineage, Dataset, DatasetField
from app.models.identity import GroupMember, GroupRole, Role, User, UserRole
from app.models.performance import DashboardPerformanceLog, WidgetPerformanceLog

router = APIRouter(prefix="/dashboards", tags=["Dashboards, Designer & Interactive Analytics"])

ALL_30_CHART_TYPES = {
    "bar", "horizontal_bar", "grouped_bar", "stacked_bar", "stacked_bar_100",
    "line", "area", "stacked_area",
    "pie", "donut", "scatter", "bubble", "radar",
    "treemap", "sunburst", "heatmap", "waterfall", "funnel",
    "gauge", "bullet", "kpi", "progress", "table", "enterprise_table", "pivot_table", "matrix",
    "calendar_heatmap", "histogram", "boxplot", "candlestick",
    "geo_map", "sankey", "combo", "bpmn",
}


class DashboardCreate(BaseModel):
    workspace_id: Optional[str] = None
    title: str
    description: str = ""
    theme_id: Optional[str] = None
    is_template: bool = False
    is_public: bool = False
    settings_json: Optional[dict[str, Any]] = None
    allow_public_restricted: Optional[bool] = None
    public_restricted_reason: Optional[str] = None
    public_override_reason: Optional[str] = None
    override_reason: Optional[str] = None


class DashboardUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    theme_id: Optional[str] = None
    is_public: Optional[bool] = None
    refresh_interval_sec: Optional[int] = None
    settings_json: Optional[dict[str, Any]] = None
    expected_updated_at: Optional[str] = None
    allow_public_restricted: Optional[bool] = None
    public_restricted_reason: Optional[str] = None
    public_override_reason: Optional[str] = None
    override_reason: Optional[str] = None


class ShareDashboardBody(BaseModel):
    allow_public_restricted: Optional[bool] = None
    public_restricted_reason: Optional[str] = None
    public_override_reason: Optional[str] = None
    override_reason: Optional[str] = None
    reason: Optional[str] = None


class PublicOverrideBody(BaseModel):
    allow_public_restricted: bool
    reason: str = ""


class PageCreate(BaseModel):
    title: str
    is_drill_through: bool = False


class LayoutSaveRequest(BaseModel):
    page_id: str
    columns_count: int = 12
    row_height: int = 42
    gap_px: int = 16
    grid_enabled: bool = True
    items: list[dict[str, Any]]  # [{i, x, y, w, h}]
    expected_updated_at: Optional[str] = None


class WidgetCreate(BaseModel):
    page_id: str
    title: str
    description: str = ""
    chart_type: str = "bar"
    dataset_id: Optional[str] = None
    layout_x: int = 0
    layout_y: int = 0
    layout_w: int = 6
    layout_h: int = 7
    query_mode: str = "visual"
    sql_text: Optional[str] = None
    visual_spec: dict[str, Any] = {}
    style: dict[str, Any] = {}
    visualization: dict[str, Any] = {"show_legend": True, "show_tooltip": True}
    interactions: dict[str, Any] = {"cross_filter": True}
    visibility_rules: dict[str, Any] = {}
    label_overrides: dict[str, Any] = {}
    table_settings: dict[str, Any] = {}
    drill_hierarchy: list[dict[str, Any]] = []
    drill_rules: list[dict[str, Any]] = []
    drill_through_page_id: Optional[str] = None
    root_analysis_unit: Optional[str] = None


class WidgetUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    chart_type: Optional[str] = None
    dataset_id: Optional[str] = None
    style_json: Optional[dict[str, Any]] = None
    visualization_json: Optional[dict[str, Any]] = None
    interactions_json: Optional[dict[str, Any]] = None
    advanced_json: Optional[dict[str, Any]] = None
    visibility_rules_json: Optional[dict[str, Any]] = None
    label_overrides_json: Optional[dict[str, Any]] = None
    table_settings_json: Optional[dict[str, Any]] = None
    visual_spec_json: Optional[dict[str, Any]] = None
    sql_text: Optional[str] = None
    query_mode: Optional[str] = None
    drill_hierarchy: Optional[list[dict[str, Any]]] = None
    drill_rules: Optional[list[dict[str, Any]]] = None
    drill_through_page_id: Optional[str] = None
    root_analysis_unit: Optional[str] = None


class SwitchChartRequest(BaseModel):
    target_chart_type: str


class FilterCreate(BaseModel):
    page_id: Optional[str] = None
    scope: str = "global"
    name: str
    field_name: str
    dataset_id: Optional[str] = None
    filter_type: str = "multi_select"
    operator: str = "in"
    default_value: Any = None
    target_widget_ids: list[str] = []
    excluded_widget_ids: list[str] = []
    parent_filter_id: Optional[str] = None
    is_locked: bool = False


class WidgetFilterCreate(BaseModel):
    field_name: str
    filter_type: str = "dropdown"
    operator: str = "eq"
    value: Any = None


class WidgetExecuteRequest(BaseModel):
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    drill_stack: list[dict[str, Any]] = []
    composite_filter: Optional[dict[str, Any]] = None
    analysis_unit: Optional[str] = None
    table_params: Optional[dict[str, Any]] = None
    use_cache: bool = True
    bpmn_process_name: Optional[str] = None
    bpmn_field_overrides: Optional[dict[str, Any]] = None


class WidgetTableRequest(BaseModel):
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    drill_stack: list[dict[str, Any]] = []
    composite_filter: Optional[dict[str, Any]] = None
    analysis_unit: Optional[str] = None
    analysis_unit_override: Optional[str] = None
    page: int = 1
    page_size: int = 50
    sort_by: Optional[str] = None
    sort_dir: str = "DESC"
    sort_specs: Optional[list[dict[str, Any]]] = None
    search: Optional[str] = None
    column_filters: Optional[Any] = None
    group_by: Optional[list[str]] = None
    group_path: Optional[list[dict[str, Any]]] = None
    group_sort_by: Optional[str] = None
    group_sort_dir: str = "DESC"


class WidgetDrillDetailsRequest(BaseModel):
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    composite_filter: Optional[dict[str, Any]] = None
    analysis_unit: Optional[str] = None
    breakdown_dimension: Optional[str] = None
    limit: int = 100


class BpmnDrillRequest(BaseModel):
    step_name: Optional[str] = None
    from_step: Optional[str] = None
    to_step: Optional[str] = None
    object_id: Optional[str] = None
    sla_status: Optional[str] = None
    status_filter: Optional[str] = None
    process_name: Optional[str] = None
    assignee_name: Optional[str] = None
    pending_only: bool = False
    search: Optional[str] = None
    limit: int = 100
    offset: int = 0
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    field_overrides: Optional[dict[str, Any]] = None
    usage_mode: Optional[str] = None
    usage_date_col: Optional[str] = None
    usage_month_col: Optional[str] = None
    usage_year_col: Optional[str] = None
    usage_calendar: Optional[str] = None


class PutWidgetBpmnMappingRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    mapping: dict[str, Any] = {}
    replace_all: bool = False


class BatchExecuteRequest(BaseModel):
    page_id: Optional[str] = None
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    composite_filter: Optional[dict[str, Any]] = None
    drill_states: dict[str, list[dict[str, Any]]] = {}  # widget_id -> drill_stack
    widget_analysis_units: dict[str, str] = {}
    widget_table_params: dict[str, dict[str, Any]] = {}
    use_cache: bool = True
    bpmn_process_map: dict[str, str] = {}
    bpmn_field_overrides_map: dict[str, dict[str, Any]] = {}


class StateSaveRequest(BaseModel):
    active_page_id: Optional[str] = None
    filter_state: dict[str, Any] = {}
    drill_state: dict[str, Any] = {}
    widget_overrides: dict[str, Any] = {}


def _is_explicit_deny(
    db: Session,
    user: User,
    resource_type: str,
    resource_id: str,
    action: str,
    parent_chain: Optional[list[tuple[str, str]]] = None,
) -> bool:
    dec = permission_resolver.resolve(db, user, resource_type, resource_id, action, parent_chain=parent_chain)
    return (not dec.allowed) and dec.reason.startswith("explicit_deny")


def _check_optimistic_concurrency(dash: Dashboard, expected_updated_at: Optional[str]) -> None:
    if not expected_updated_at or not dash.updated_at:
        return
    actual = dash.updated_at.isoformat()
    # Normalize naive vs tz-aware ISO strings by stripping trailing Z/+00:00 if needed for comparison
    norm_exp = expected_updated_at.replace("Z", "+00:00")
    norm_act = actual.replace("Z", "+00:00")
    if norm_exp != norm_act and norm_exp[:19] != norm_act[:19]:
        raise HTTPException(
            status_code=409,
            detail="Dashboard was modified by another session. Refresh to get the latest layout and changes.",
        )


_RESERVED_PUBLIC_OVERRIDE_SETTINGS_KEYS = {
    "allow_public_restricted",
    "public_override_reason",
    "public_override_by_user_id",
    "public_override_at",
    "public_restricted_reason",
    "public_restricted_by",
    "public_restricted_at",
}


def _sanitize_client_settings(settings_in: Optional[dict[str, Any]]) -> dict[str, Any]:
    if settings_in is None:
        return {}
    if not isinstance(settings_in, dict):
        raise HTTPException(status_code=400, detail="settings_json must be a JSON object")
    for k in settings_in.keys():
        if str(k) in _RESERVED_PUBLIC_OVERRIDE_SETTINGS_KEYS:
            raise HTTPException(
                status_code=403,
                detail="Client-supplied settings cannot modify public restriction override governance",
            )
    return dict(settings_in)


def _is_org_admin_actor(db: Session, user: User) -> bool:
    try:
        direct_role_ids = [
            ur.role_id for ur in db.query(UserRole).filter(UserRole.user_id == user.id).all()
        ]
        group_ids = [
            gm.group_id for gm in db.query(GroupMember).filter(GroupMember.user_id == user.id).all()
        ]
        group_role_ids = (
            [gr.role_id for gr in db.query(GroupRole).filter(GroupRole.group_id.in_(group_ids)).all()]
            if group_ids
            else []
        )
        role_ids = list(set(direct_role_ids + group_role_ids))
        if not role_ids:
            return False
        roles = (
            db.query(Role)
            .filter(Role.id.in_(role_ids), Role.organization_id == user.organization_id)
            .all()
        )
        if any(r.is_super_admin for r in roles):
            return True
        if any(
            (r.slug or "").lower() in ("super_admin", "org_admin", "security_admin", "dashboard_admin")
            for r in roles
        ):
            return True
        return permission_resolver.resolve(db, user, "admin", "*", "edit").allowed
    except Exception:
        return False


def _actor_can_override_public_restricted(db: Session, user: User, resource_id: str) -> bool:
    try:
        if not _is_org_admin_actor(db, user):
            return False
        dec = permission_resolver.resolve(db, user, "dashboard", resource_id, "public_restricted_override")
        return bool(dec.allowed)
    except Exception:
        return False


def _verify_public_override_authority(
    db: Session,
    user: User,
    resource_id: str,
    ip_address: Optional[str] = None,
    operation: str = "override",
) -> None:
    try:
        is_admin = _is_org_admin_actor(db, user)
        dec = permission_resolver.resolve(db, user, "dashboard", resource_id, "public_restricted_override")
    except Exception as exc:
        record_audit(
            db,
            user.organization_id,
            "public_restricted_override_denied",
            "dashboard",
            status="denied",
            user_id=user.id,
            username=user.username,
            resource_id=resource_id,
            ip_address=ip_address,
            details={"reason": f"fail_closed_resolver_error:{type(exc).__name__}", "operation": operation},
        )
        raise HTTPException(status_code=403, detail="Public restriction override authorization failed (fail closed)")

    if not is_admin or not dec.allowed:
        record_audit(
            db,
            user.organization_id,
            "public_restricted_override_denied",
            "dashboard",
            status="denied",
            user_id=user.id,
            username=user.username,
            resource_id=resource_id,
            ip_address=ip_address,
            details={
                "is_org_admin": is_admin,
                "permission_reason": dec.reason,
                "operation": operation,
            },
        )
        raise HTTPException(
            status_code=403,
            detail="Only an explicitly authorized organization administrator holding dashboard:public_restricted_override may manage this override",
        )


def _validate_override_reason(reason: Optional[str], enabling: bool) -> str:
    clean = (reason or "").strip()
    if enabling and len(clean) < 3:
        raise HTTPException(
            status_code=400,
            detail="Explicit override reason (at least 3 characters) is required to enable allow_public_restricted",
        )
    return clean


def _apply_public_override_change(
    db: Session,
    user: User,
    dash: Dashboard,
    enable: bool,
    reason: Optional[str],
    ip_address: Optional[str],
    operation: str,
) -> None:
    _verify_public_override_authority(db, user, dash.id, ip_address=ip_address, operation=operation)
    clean_reason = _validate_override_reason(reason, enabling=enable)
    now_dt = datetime.now(timezone.utc)
    prev_val = bool(dash.allow_public_restricted)
    prev_reason = dash.public_restricted_reason
    effective_reason = clean_reason if enable else (clean_reason or "Revoked by authorized administrator")

    dash.allow_public_restricted = bool(enable)
    dash.public_restricted_reason = effective_reason
    dash.public_restricted_by = user.id
    dash.public_restricted_at = now_dt
    if isinstance(dash.settings_json, dict) and any(
        k in dash.settings_json for k in _RESERVED_PUBLIC_OVERRIDE_SETTINGS_KEYS
    ):
        cleaned = dict(dash.settings_json)
        for k in _RESERVED_PUBLIC_OVERRIDE_SETTINGS_KEYS:
            cleaned.pop(k, None)
        dash.settings_json = cleaned

    record_audit(
        db,
        user.organization_id,
        "public_restricted_override_changed",
        "dashboard",
        status="success",
        user_id=user.id,
        username=user.username,
        resource_id=dash.id,
        ip_address=ip_address,
        before_state={"allow_public_restricted": prev_val, "reason": prev_reason},
        after_state={
            "allow_public_restricted": bool(enable),
            "reason": effective_reason,
            "timestamp": now_dt.isoformat(),
        },
        details={
            "actor_id": user.id,
            "actor_username": user.username,
            "organization_id": user.organization_id,
            "dashboard_id": dash.id,
            "previous_value": prev_val,
            "new_value": bool(enable),
            "reason": effective_reason,
            "operation": operation,
            "timestamp": now_dt.isoformat(),
        },
        commit=False,
    )


def _has_verified_public_override(db: Session, org_id: str, dash: Dashboard) -> bool:
    try:
        if dash.allow_public_restricted is not True:
            return False
        if not (dash.public_restricted_reason or "").strip():
            return False
        if not dash.public_restricted_by:
            return False
        actor = (
            db.query(User)
            .filter(User.id == dash.public_restricted_by, User.organization_id == org_id)
            .first()
        )
        return actor is not None
    except Exception:
        return False


def _assert_dataset_public_safe(db: Session, org_id: str, ds: Dataset) -> None:
    safe, reason = inspect_dataset_public_safety(db, org_id, ds)
    if not safe:
        raise HTTPException(
            status_code=403,
            detail=f"Public sharing blocked by data protection policy: {reason}",
        )


def _collect_dashboard_datasets_strict(db: Session, org_id: str, dash: Dashboard) -> list[Dataset]:
    widgets = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
    if not widgets:
        return []
    w_ids = [w.id for w in widgets]
    wqs = {wq.widget_id: wq for wq in db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(w_ids)).all()}
    org_datasets = db.query(Dataset).filter(Dataset.organization_id == org_id).all()
    org_ds_by_id = {d.id: d for d in org_datasets}
    org_ds_by_tbl = {d.warehouse_table.lower(): d for d in org_datasets if d.warehouse_table}

    collected: dict[str, Dataset] = {}

    def _require_same_org_dataset_id(ds_id: Optional[str]) -> None:
        if not ds_id:
            return
        if ds_id in org_ds_by_id:
            collected[ds_id] = org_ds_by_id[ds_id]
            return
        raise HTTPException(
            status_code=403,
            detail="Cross-organization dataset exposure is forbidden on public dashboards",
        )

    for w in widgets:
        wq = wqs.get(w.id)
        _require_same_org_dataset_id(w.dataset_id)
        if wq:
            _require_same_org_dataset_id(wq.dataset_id)
            if wq.visual_spec_json:
                for j in wq.visual_spec_json.get("joins", []) or []:
                    _require_same_org_dataset_id(j.get("dataset_id"))
            if wq.query_mode == "sql" and wq.sql_text:
                try:
                    refs = validate_readonly_sql_ast(wq.sql_text, dialect="duckdb")
                except Exception as exc:
                    raise HTTPException(status_code=403, detail=f"Public widget SQL rejected: {exc}")
                for tbl in refs:
                    d_match = org_ds_by_tbl.get(tbl.lower())
                    if not d_match:
                        raise HTTPException(
                            status_code=403,
                            detail=f"Public widget SQL references dataset '{tbl}' outside organization scope",
                        )
                    collected[d_match.id] = d_match

    return list(collected.values())


def _assert_dashboard_public_safe(db: Session, org_id: str, dash: Dashboard) -> None:
    try:
        datasets = _collect_dashboard_datasets_strict(db, org_id, dash)
        override_verified = _has_verified_public_override(db, org_id, dash)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=403,
            detail=f"Public safety policy verification failed ({type(exc).__name__})",
        )

    if override_verified:
        return

    for ds_item in datasets:
        _assert_dataset_public_safe(db, org_id, ds_item)


def _enforce_widget_dataset_permissions(
    db: Session,
    user: User,
    dataset_id: Optional[str],
    query_mode: str,
    sql_text: Optional[str],
    visual_spec: Optional[dict[str, Any]],
    ip_address: Optional[str] = None,
) -> None:
    if dataset_id:
        ds = get_dataset_for_org(db, dataset_id, user.organization_id)
        enforce_permission(db, user, "dataset", ds.id, "view", ip_address=ip_address)
    if visual_spec:
        for j in visual_spec.get("joins", []) or []:
            jid = j.get("dataset_id")
            if jid:
                jds = get_dataset_for_org(db, str(jid), user.organization_id)
                enforce_permission(db, user, "dataset", jds.id, "view", ip_address=ip_address)
    if query_mode == "sql" and sql_text:
        org_map = list_org_allowed_dataset_tables(db, user.organization_id)
        try:
            refs = validate_readonly_sql_ast(
                sql_text, allowed_tables=set(org_map.keys()), require_table_allowlist=True
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid widget SQL: {exc}")
        for tbl in refs:
            ref_ds = org_map.get(tbl.lower())
            if ref_ds:
                enforce_permission(db, user, "dataset", ref_ds.id, "view", ip_address=ip_address)


def _enforce_widget_public_safety(
    db: Session,
    user: User,
    dash: Dashboard,
    dataset_id: Optional[str],
    query_mode: str,
    sql_text: Optional[str],
    visual_spec: Optional[dict[str, Any]],
) -> None:
    if not dash.is_public:
        return
    org_id = user.organization_id
    referenced: dict[str, Dataset] = {}
    if dataset_id:
        ds = get_dataset_for_org(db, dataset_id, org_id)
        referenced[ds.id] = ds
    if visual_spec:
        for j in visual_spec.get("joins", []) or []:
            jid = j.get("dataset_id")
            if jid:
                jds = get_dataset_for_org(db, str(jid), org_id)
                referenced[jds.id] = jds
    if query_mode == "sql" and sql_text:
        org_map = list_org_allowed_dataset_tables(db, org_id)
        try:
            refs = validate_readonly_sql_ast(
                sql_text, allowed_tables=set(org_map.keys()), require_table_allowlist=True
            )
        except Exception as exc:
            raise HTTPException(status_code=403, detail=f"Public widget SQL rejected: {exc}")
        for tbl in refs:
            ref_ds = org_map.get(tbl.lower())
            if not ref_ds:
                raise HTTPException(
                    status_code=403,
                    detail=f"Public widget SQL references dataset '{tbl}' outside organization scope",
                )
            referenced[ref_ds.id] = ref_ds

    unsafe_reasons: list[str] = []
    for ds_item in referenced.values():
        safe, reason = inspect_dataset_public_safety(db, org_id, ds_item)
        if not safe:
            unsafe_reasons.append(reason)
    if not unsafe_reasons:
        return

    if _has_verified_public_override(db, org_id, dash) and _actor_can_override_public_restricted(
        db, user, dash.id
    ):
        return

    raise HTTPException(
        status_code=403,
        detail=f"Public sharing blocked by data protection policy: {unsafe_reasons[0]}",
    )


def _execute_public_sql_widget(
    db: Session,
    org_id: str,
    ds: Dataset,
    sql_text: str,
    filters: list[dict[str, Any]],
    named_params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Executes a public SQL widget strictly bound to its single registered dataset `ds.warehouse_table`,
    enforcing public CLS/masking/all-RLS CTE isolation BEFORE user SQL executes.
    """
    from app.engines.query_engine import _bind_named_params, _combine_ctes
    from app.engines.filter_engine import compile_filters_to_sql

    cleaned_sql = (sql_text or "").strip().rstrip(";")
    bound_sql, bound_params = _bind_named_params(cleaned_sql, named_params or {})
    validate_readonly_sql_ast(
        bound_sql,
        allowed_tables={ds.warehouse_table},
        dialect="duckdb",
        require_table_allowlist=True,
    )
    sc = build_public_data_security_context(db, org_id, ds.id)
    cols_meta = warehouse.describe_table(ds.warehouse_table)
    cte_sql, cte_params, vis_cols = build_security_cte_sql(
        ds.warehouse_table, cols_meta, sc, source_schema="main"
    )
    if sc.hidden_columns:
        for tqual, cname in extract_ast_column_references(bound_sql, dialect="duckdb"):
            if (not tqual or tqual.lower() == ds.warehouse_table.lower()) and cname in sc.hidden_columns:
                raise PermissionError(f"Access denied to hidden column '{cname}'")

    final_sql = _combine_ctes([cte_sql], bound_sql)
    final_params = list(cte_params) + list(bound_params)
    if filters:
        for flt in filters:
            if flt.get("is_active") is False:
                continue
            ff = str(flt.get("field_name") or flt.get("field") or "").strip()
            if ff and ff in sc.hidden_columns:
                raise PermissionError(f"Access denied to hidden column '{ff}' in filter")
        fc = compile_filters_to_sql(filters, available_columns=set(vis_cols))
        if fc["where_clauses"]:
            final_sql = f"SELECT * FROM ({final_sql}) AS _qf WHERE {' AND '.join(fc['where_clauses'])}"
            final_params.extend(fc["params"])

    raw_res = warehouse.execute_query(final_sql, final_params, limit=1000)
    cols, rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], sc)
    return {
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": raw_res["execution_ms"],
    }


def _serialize_dashboard(db: Session, dash: Dashboard, user: User) -> dict[str, Any]:
    pages = (
        db.query(DashboardPage)
        .filter(DashboardPage.dashboard_id == dash.id)
        .order_by(DashboardPage.page_order.asc())
        .all()
    )
    widgets_all = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
    dash_filters = db.query(DashboardFilter).filter(DashboardFilter.dashboard_id == dash.id).all()
    theme = db.query(DashboardTheme).filter(DashboardTheme.id == dash.theme_id).first() if dash.theme_id else None

    w_ids = [w.id for w in widgets_all]
    ds_ids = list({w.dataset_id for w in widgets_all if w.dataset_id})
    page_ids = [p.id for p in pages]

    cfg_map = (
        {c.widget_id: c for c in db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(w_ids)).all()}
        if w_ids
        else {}
    )
    wq_map = (
        {q.widget_id: q for q in db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(w_ids)).all()}
        if w_ids
        else {}
    )
    wdr_map = (
        {d.widget_id: d for d in db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id.in_(w_ids)).all()}
        if w_ids
        else {}
    )
    wf_map: dict[str, list[WidgetFilter]] = {}
    if w_ids:
        for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id.in_(w_ids)).all():
            wf_map.setdefault(wf.widget_id, []).append(wf)
    ds_map = (
        {d.id: d for d in db.query(Dataset).filter(Dataset.id.in_(ds_ids)).all()}
        if ds_ids
        else {}
    )
    lay_map = (
        {l.page_id: l for l in db.query(DashboardLayout).filter(DashboardLayout.page_id.in_(page_ids)).all()}
        if page_ids
        else {}
    )

    visible_widgets = []
    for w in widgets_all:
        parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
        dec = permission_resolver.resolve(db, user, "widget", w.id, "view", parent_chain=parent_chain)
        if not dec.allowed:
            continue
        cfg = cfg_map.get(w.id)
        wq = wq_map.get(w.id)
        wdr = wdr_map.get(w.id)
        wfs = wf_map.get(w.id, [])
        ds = ds_map.get(w.dataset_id) if w.dataset_id else None

        can_edit_w = permission_resolver.resolve(db, user, "widget", w.id, "edit", parent_chain).allowed
        can_del_w = (
            permission_resolver.resolve(db, user, "widget", w.id, "delete", parent_chain).allowed
            and not _is_explicit_deny(db, user, "dashboard", dash.id, "delete_widget")
        )
        can_drill_w = permission_resolver.resolve(
            db, user, "drill_down", w.id, "drill_down", parent_chain + [("widget", w.id)]
        ).allowed
        can_chart_w = can_edit_w or permission_resolver.resolve(db, user, "widget", w.id, "change_chart_type", parent_chain).allowed
        can_style_w = can_edit_w or permission_resolver.resolve(db, user, "widget", w.id, "change_style", parent_chain).allowed
        can_filter_w = can_edit_w or permission_resolver.resolve(db, user, "widget", w.id, "change_filter", parent_chain).allowed
        can_export_w = permission_resolver.resolve(db, user, "widget", w.id, "export", parent_chain).allowed

        visible_widgets.append({
            "id": w.id,
            "dashboard_id": w.dashboard_id,
            "page_id": w.page_id,
            "title": w.title,
            "description": w.description,
            "chart_type": w.chart_type,
            "dataset_id": w.dataset_id,
            "dataset_freshness": {
                "status": ds.freshness_status if ds else "unknown",
                "last_refreshed_at": ds.last_refreshed_at if ds else None,
                "row_count": ds.row_count if ds else 0,
                "data_version": ds.data_version if ds else 1,
            },
            "layout": {"x": w.layout_x, "y": w.layout_y, "w": w.layout_w, "h": w.layout_h},
            "config": {
                "style": cfg.style_json if cfg else {},
                "visualization": cfg.visualization_json if cfg else {},
                "interactions": cfg.interactions_json if cfg else {},
                "advanced": cfg.advanced_json if cfg else {},
                "visibility_rules": (cfg.visibility_rules_json if cfg else None) or {},
                "label_overrides": (cfg.label_overrides_json if cfg else None) or {},
                "table_settings": (cfg.table_settings_json if cfg else None) or {},
            },
            "query": {
                "query_mode": wq.query_mode if wq else "visual",
                "sql_text": wq.sql_text if wq else None,
                "visual_spec": wq.visual_spec_json if wq else {},
                "parameters": wq.parameters_json if wq else {},
            },
            "drill_rule": {
                "hierarchy": wdr.hierarchy_json if wdr else [],
                "level_rules": wdr.level_rules_json if wdr else [],
                "drill_through_page_id": wdr.drill_through_page_id if wdr else None,
                "root_analysis_unit": wdr.root_analysis_unit if wdr else None,
            },
            "widget_filters": [
                {
                    "id": wf.id, "field_name": wf.field_name, "filter_type": wf.filter_type,
                    "operator": wf.operator, "value": wf.value_json, "is_active": wf.is_active,
                }
                for wf in wfs
            ],
            "permissions": {
                "view": True,
                "edit": can_edit_w,
                "delete": can_del_w,
                "drill_down": can_drill_w,
                "change_chart_type": can_chart_w,
                "change_style": can_style_w,
                "change_filter": can_filter_w,
                "export": can_export_w,
            },
        })

    layouts_by_page = {}
    for p in pages:
        lay = lay_map.get(p.id)
        layouts_by_page[p.id] = {
            "columns_count": lay.columns_count if lay else 12,
            "row_height": lay.row_height if lay else 42,
            "gap_px": lay.gap_px if lay else 16,
            "grid_enabled": lay.grid_enabled if lay else True,
        }

    return {
        "id": dash.id,
        "workspace_id": dash.workspace_id,
        "title": dash.title,
        "description": dash.description,
        "theme_id": dash.theme_id,
        "theme": {
            "id": theme.id, "name": theme.name, "slug": theme.slug, "mode": theme.mode, "tokens": theme.tokens_json
        } if theme else None,
        "is_public": dash.is_public,
        "is_template": dash.is_template,
        "embed_token": dash.embed_token,
        "allow_public_restricted": bool(dash.allow_public_restricted),
        "public_restricted_reason": dash.public_restricted_reason,
        "public_restricted_by": dash.public_restricted_by,
        "public_restricted_at": dash.public_restricted_at,
        "refresh_interval_sec": dash.refresh_interval_sec,
        "settings": dash.settings_json,
        "pages": [
            {
                "id": p.id, "title": p.title, "page_order": p.page_order,
                "is_drill_through": p.is_drill_through, "layout_settings": layouts_by_page.get(p.id, {}),
            }
            for p in pages
        ],
        "widgets": visible_widgets,
        "filters": [
            {
                "id": f.id, "page_id": f.page_id, "scope": f.scope, "name": f.name,
                "field_name": f.field_name, "dataset_id": f.dataset_id, "filter_type": f.filter_type,
                "operator": f.operator, "default_value": f.default_value_json,
                "target_widget_ids": f.target_widget_ids, "excluded_widget_ids": f.excluded_widget_ids,
                "parent_filter_id": f.parent_filter_id, "is_locked": f.is_locked,
            }
            for f in dash_filters
        ],
        "permissions": {
            "view": True,
            "edit": permission_resolver.resolve(db, user, "dashboard", dash.id, "edit").allowed,
            "delete": permission_resolver.resolve(db, user, "dashboard", dash.id, "delete").allowed,
            "add_widget": permission_resolver.resolve(db, user, "dashboard", dash.id, "add_widget").allowed,
            "delete_widget": permission_resolver.resolve(db, user, "dashboard", dash.id, "delete_widget").allowed,
            "add_page": permission_resolver.resolve(db, user, "dashboard", dash.id, "add_page").allowed,
            "delete_page": permission_resolver.resolve(db, user, "dashboard", dash.id, "delete_page").allowed,
            "change_layout": permission_resolver.resolve(db, user, "dashboard", dash.id, "change_layout").allowed,
            "change_theme": permission_resolver.resolve(db, user, "dashboard", dash.id, "change_theme").allowed,
            "manage_filters": permission_resolver.resolve(db, user, "dashboard", dash.id, "manage_filters").allowed,
            "export": permission_resolver.resolve(db, user, "dashboard", dash.id, "export").allowed,
            "share": permission_resolver.resolve(db, user, "dashboard", dash.id, "share").allowed,
            "public_restricted_override": _actor_can_override_public_restricted(db, user, dash.id),
        },
        "updated_at": dash.updated_at,
    }


@router.get("/public/{embed_token}")
def get_public_dashboard(embed_token: str, request: Request, db: Session = Depends(get_db)):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "public_dash", ip=ip, ip_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN, window_seconds=60
    )

    row = (
        db.query(Dashboard, Workspace.organization_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Dashboard.embed_token == embed_token, Dashboard.is_public == True)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Shared dashboard not found or not public")
    dash, dash_org_id = row
    enforce_scoped_rate_limit(
        "public_dash_org",
        org_id=dash_org_id,
        org_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN * 4,
        window_seconds=60,
    )
    _assert_dashboard_public_safe(db, dash_org_id, dash)
    override_verified = _has_verified_public_override(db, dash_org_id, dash)

    pages = db.query(DashboardPage).filter(DashboardPage.dashboard_id == dash.id).order_by(DashboardPage.page_order.asc()).all()
    widgets = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
    theme = db.query(DashboardTheme).filter(DashboardTheme.id == dash.theme_id).first() if dash.theme_id else None
    w_ids = [w.id for w in widgets]
    wq_map = {q.widget_id: q for q in db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(w_ids)).all()} if w_ids else {}
    cfg_map = {c.widget_id: c for c in db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(w_ids)).all()} if w_ids else {}
    wdr_map = {d.widget_id: d for d in db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id.in_(w_ids)).all()} if w_ids else {}

    out_widgets = []
    for w in widgets:
        wq = wq_map.get(w.id)
        cfg = cfg_map.get(w.id)
        wdr = wdr_map.get(w.id)
        target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == target_ds_id, Dataset.organization_id == dash_org_id)
            .first()
            if target_ds_id
            else None
        )
        data: dict[str, Any] = {"columns": [], "rows": []}
        if ds and wq:
            try:
                if not override_verified:
                    _assert_dataset_public_safe(db, dash_org_id, ds)
                if wq.query_mode == "sql" and wq.sql_text:
                    data = _execute_public_sql_widget(
                        db, dash_org_id, ds, wq.sql_text, [], named_params=wq.parameters_json or {}
                    )
                elif w.chart_type == "bpmn":
                    data = execute_bpmn_widget_sql(
                        db,
                        ds,
                        wq.visual_spec_json or {},
                        cfg.visualization_json if cfg else {},
                        [],
                        [],
                        [],
                        public_mode=True,
                        widget_id=w.id,
                    )
                else:
                    sec_bundle: dict[str, Any] = {}
                    sql, params, _ = build_visual_query_sql(
                        db,
                        ds,
                        wq.visual_spec_json or {},
                        [],
                        [],
                        [],
                        raw_mode=False,
                        public_mode=True,
                        security_bundle_out=sec_bundle,
                    )
                    raw_res = warehouse.execute_query(sql, params)
                    eff_ctx = sec_bundle.get("merged_sec_ctx") or build_public_data_security_context(db, dash_org_id, ds.id)
                    vis_cols, vis_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], eff_ctx)
                    data = {"columns": vis_cols, "rows": vis_rows, "row_count": len(vis_rows), "execution_ms": raw_res["execution_ms"]}
            except Exception:
                pass
        out_widgets.append({
            "id": w.id,
            "page_id": w.page_id,
            "title": w.title,
            "chart_type": w.chart_type,
            "layout": {"x": w.layout_x, "y": w.layout_y, "w": w.layout_w, "h": w.layout_h},
            "config": {
                "style": cfg.style_json if cfg else {},
                "visualization": cfg.visualization_json if cfg else {},
                "interactions": cfg.interactions_json if cfg else {"cross_filter": True},
                "visibility_rules": (cfg.visibility_rules_json if cfg else None) or {},
                "label_overrides": (cfg.label_overrides_json if cfg else None) or {},
                "table_settings": (cfg.table_settings_json if cfg else None) or {},
            },
            "query": {
                "query_mode": wq.query_mode if wq else "visual",
                "visual_spec": wq.visual_spec_json if wq else {},
            },
            "drill_rule": {
                "hierarchy": wdr.hierarchy_json if wdr else [],
                "level_rules": wdr.level_rules_json if wdr else [],
                "root_analysis_unit": wdr.root_analysis_unit if wdr else None,
            },
            "data": data,
        })
    all_themes = (
        db.query(DashboardTheme)
        .filter((DashboardTheme.is_builtin == True) | (DashboardTheme.organization_id == dash_org_id))
        .all()
    )
    serialized_themes = [
        {"id": th.id, "name": th.name, "slug": th.slug, "mode": th.mode, "tokens": th.tokens_json}
        for th in all_themes
    ]
    return {
        "id": dash.id,
        "title": dash.title,
        "description": dash.description,
        "theme": {
            "id": theme.id, "name": theme.name, "slug": theme.slug, "mode": theme.mode, "tokens": theme.tokens_json
        } if theme else None,
        "themes": serialized_themes,
        "available_themes": serialized_themes,
        "pages": [{"id": p.id, "title": p.title} for p in pages],
        "widgets": out_widgets,
    }


@router.post("/public/{embed_token}/execute-batch")
def execute_public_dashboard_batch(
    embed_token: str,
    body: BatchExecuteRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "public_batch", ip=ip, ip_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN, window_seconds=60
    )

    row = (
        db.query(Dashboard, Workspace.organization_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Dashboard.embed_token == embed_token, Dashboard.is_public == True)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Shared dashboard not found or not public")
    dash, dash_org_id = row
    enforce_scoped_rate_limit(
        "public_batch_org",
        org_id=dash_org_id,
        org_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN * 4,
        window_seconds=60,
    )
    _assert_dashboard_public_safe(db, dash_org_id, dash)
    override_verified = _has_verified_public_override(db, dash_org_id, dash)

    t0 = time.perf_counter()
    widgets = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
    w_ids = [w.id for w in widgets]
    wq_map = {q.widget_id: q for q in db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(w_ids)).all()} if w_ids else {}
    wdr_map = {d.widget_id: d for d in db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id.in_(w_ids)).all()} if w_ids else {}
    wcfg_map = {c.widget_id: c for c in db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(w_ids)).all()} if w_ids else {}
    results: dict[str, Any] = {}

    for w in widgets:
        wq = wq_map.get(w.id)
        wdr = wdr_map.get(w.id)
        wcfg = wcfg_map.get(w.id)
        target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == target_ds_id, Dataset.organization_id == dash_org_id)
            .first()
            if target_ds_id
            else None
        )
        visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}
        d_stack = body.drill_states.get(w.id, [])
        raw_tbl_settings = (wcfg.table_settings_json if wcfg else None) or {}
        drill_info = resolve_drill_state(
            db,
            None,
            w,
            wdr,
            d_stack,
            widget_default_analysis_unit=visual_spec.get("analysis_unit"),
            table_settings=raw_tbl_settings,
            public_mode=True,
        )
        eff_dim = drill_info["effective_dimension"]
        eff_chart = drill_info["effective_chart_type"]
        eff_unit = (body.widget_analysis_units or {}).get(w.id) or drill_info["effective_analysis_unit"]
        eff_tbl_settings = drill_info.get("effective_table_settings") or raw_tbl_settings

        eff_filters = list(body.active_filters or [])
        for cf in body.cross_filters or []:
            if cf.get("source_widget_id") != w.id:
                eff_filters.append(cf)
        eff_filters.extend(drill_info["drill_filters"])
        if body.composite_filter:
            visual_spec["composite_filter"] = body.composite_filter

        data: dict[str, Any] = {"columns": [], "rows": [], "row_count": 0, "execution_ms": 0.0}
        if ds and wq:
            try:
                if not override_verified:
                    _assert_dataset_public_safe(db, dash_org_id, ds)
                if wq.query_mode == "sql" and wq.sql_text:
                    data = _execute_public_sql_widget(
                        db, dash_org_id, ds, wq.sql_text, eff_filters, named_params=wq.parameters_json or {}
                    )
                elif eff_chart == "bpmn":
                    data = execute_bpmn_widget_sql(
                        db,
                        ds,
                        visual_spec,
                        wcfg.visualization_json if wcfg else {},
                        eff_filters,
                        [],
                        [],
                        public_mode=True,
                        process_name_override=(body.bpmn_process_map or {}).get(w.id),
                        field_overrides=(body.bpmn_field_overrides_map or {}).get(w.id),
                        widget_id=w.id,
                    )
                elif eff_chart in ("table", "enterprise_table") and (
                    drill_info["is_raw_level"]
                    or not visual_spec.get("x_field")
                    or visual_spec.get("aggregation") in (None, "", "RAW", "NONE")
                    or eff_tbl_settings.get("mode") == "enterprise_table"
                    or eff_unit == "process_type"
                ):
                    data = execute_enterprise_table_query(
                        db,
                        ds,
                        public_mode=True,
                        table_settings=eff_tbl_settings,
                        visual_spec=visual_spec,
                        filters=eff_filters,
                        composite_filter=body.composite_filter or visual_spec.get("composite_filter"),
                        label_overrides=(wcfg.label_overrides_json if wcfg else None) or {},
                        analysis_unit=eff_unit,
                    )
                else:
                    sec_bundle: dict[str, Any] = {}
                    sql, params, _ = build_visual_query_sql(
                        db,
                        ds,
                        visual_spec,
                        eff_filters,
                        [],
                        [],
                        override_dimension=eff_dim,
                        raw_mode=False,
                        public_mode=True,
                        security_bundle_out=sec_bundle,
                        override_analysis_unit=eff_unit,
                        override_case_id_field=drill_info.get("effective_case_id_field"),
                    )
                    raw_res = warehouse.execute_query(sql, params)
                    eff_ctx = sec_bundle.get("merged_sec_ctx") or build_public_data_security_context(db, dash_org_id, ds.id)
                    vis_cols, vis_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], eff_ctx)
                    data = {
                        "columns": vis_cols,
                        "rows": vis_rows,
                        "row_count": len(vis_rows),
                        "execution_ms": raw_res["execution_ms"],
                        "analysis_unit": eff_unit,
                    }
            except Exception:
                data = {"columns": [], "rows": [], "error": "Widget query could not be executed"}

        results[w.id] = {
            "widget_id": w.id,
            "effective_chart_type": eff_chart,
            "drill": {
                "level": drill_info["level"],
                "breadcrumbs": drill_info["breadcrumbs"],
                "can_drill_down": drill_info["can_drill_down"],
                "effective_dimension": eff_dim,
                "effective_analysis_unit": eff_unit,
                "canonical_analysis_unit": drill_info.get("canonical_analysis_unit"),
                "effective_table_settings": eff_tbl_settings,
                "sync_filters": drill_info["sync_filters"],
            },
            **data,
        }

    return {
        "dashboard_id": dash.id,
        "load_ms": round((time.perf_counter() - t0) * 1000, 3),
        "widgets": results,
    }


@router.get("/workspaces")
def list_workspaces(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Workspace).filter(Workspace.organization_id == user.organization_id).all()
    return [{"id": w.id, "name": w.name, "description": w.description} for w in rows]


@router.get("/templates")
def list_templates(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Dashboard)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Workspace.organization_id == user.organization_id, Dashboard.is_template == True)
        .all()
    )
    visible = []
    for d in rows:
        if d.is_public or permission_resolver.resolve(db, user, "dashboard", d.id, "view").allowed:
            visible.append({"id": d.id, "title": d.title, "description": d.description, "theme_id": d.theme_id})
    return visible


@router.get("")
def list_dashboards(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    all_dash = (
        db.query(Dashboard)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Workspace.organization_id == user.organization_id)
        .all()
    )
    dash_ids = [d.id for d in all_dash]
    widget_counts: dict[str, int] = (
        dict(
            db.query(Widget.dashboard_id, func.count(Widget.id))
            .filter(Widget.dashboard_id.in_(dash_ids))
            .group_by(Widget.dashboard_id)
            .all()
        )
        if dash_ids
        else {}
    )
    visible = []
    for d in all_dash:
        dec = permission_resolver.resolve(db, user, "dashboard", d.id, "view")
        if dec.allowed or (d.is_public and "deny" not in (dec.reason or "").lower()):
            visible.append({
                "id": d.id, "workspace_id": d.workspace_id, "title": d.title,
                "description": d.description, "theme_id": d.theme_id, "is_public": d.is_public,
                "is_template": d.is_template, "updated_at": d.updated_at,
                "widget_count": int(widget_counts.get(d.id, 0)),
            })
    return visible


@router.post("")
def create_dashboard(
    body: DashboardCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "dashboard", "*", "add", ip_address=ip)
    if body.is_public:
        enforce_permission(db, user, "dashboard", "*", "share", ip_address=ip)
    sanitized_settings = _sanitize_client_settings(body.settings_json)
    override_reason_raw = body.public_restricted_reason or body.public_override_reason or body.override_reason
    if body.allow_public_restricted is not None:
        _verify_public_override_authority(db, user, "*", ip_address=ip, operation="create")
        clean_override_reason = _validate_override_reason(
            override_reason_raw, enabling=bool(body.allow_public_restricted)
        )
    else:
        clean_override_reason = None

    if body.workspace_id:
        ws = get_workspace_for_org(db, body.workspace_id, user.organization_id)
    else:
        ws = get_default_workspace_for_org(db, user.organization_id)
        if not ws:
            raise HTTPException(status_code=404, detail="Workspace not found")
    if body.theme_id:
        get_theme_for_org(db, body.theme_id, user.organization_id)

    now_dt = datetime.now(timezone.utc)
    d = Dashboard(
        workspace_id=ws.id,
        title=body.title,
        description=body.description,
        theme_id=body.theme_id,
        is_template=body.is_template,
        is_public=body.is_public,
        embed_token=secrets.token_urlsafe(24) if body.is_public else None,
        settings_json=sanitized_settings,
        allow_public_restricted=bool(body.allow_public_restricted) if body.allow_public_restricted is not None else False,
        public_restricted_reason=(
            (clean_override_reason or "Cleared on create")
            if body.allow_public_restricted is not None
            else None
        ),
        public_restricted_by=user.id if body.allow_public_restricted is not None else None,
        public_restricted_at=now_dt if body.allow_public_restricted is not None else None,
        created_by=user.id,
    )
    db.add(d)
    db.flush()
    p = DashboardPage(dashboard_id=d.id, title="Overview", page_order=0)
    db.add(p)
    db.flush()
    db.add(DashboardLayout(page_id=p.id, columns_count=12, layout_json=[]))
    record_audit(
        db, user.organization_id, "dashboard_created", "dashboard", resource_id=d.id,
        user_id=user.id, username=user.username, ip_address=ip, commit=False
    )
    if body.allow_public_restricted is not None:
        record_audit(
            db,
            user.organization_id,
            "public_restricted_override_changed",
            "dashboard",
            status="success",
            user_id=user.id,
            username=user.username,
            resource_id=d.id,
            ip_address=ip,
            before_state={"allow_public_restricted": False, "reason": None},
            after_state={
                "allow_public_restricted": bool(body.allow_public_restricted),
                "reason": d.public_restricted_reason,
                "timestamp": now_dt.isoformat(),
            },
            details={
                "actor_id": user.id,
                "actor_username": user.username,
                "organization_id": user.organization_id,
                "dashboard_id": d.id,
                "previous_value": False,
                "new_value": bool(body.allow_public_restricted),
                "reason": d.public_restricted_reason,
                "operation": "create",
                "timestamp": now_dt.isoformat(),
            },
            commit=False,
        )
    if body.is_public:
        record_audit(
            db,
            user.organization_id,
            "dashboard_published",
            "dashboard",
            status="success",
            user_id=user.id,
            username=user.username,
            resource_id=d.id,
            ip_address=ip,
            before_state={"is_public": False},
            after_state={"is_public": True, "allow_public_restricted": bool(d.allow_public_restricted)},
            details={"operation": "create"},
            commit=False,
        )
    db.commit()
    return {
        "id": d.id,
        "title": d.title,
        "default_page_id": p.id,
        "allow_public_restricted": bool(d.allow_public_restricted),
    }


@router.get("/{dashboard_id}")
def get_dashboard(
    dashboard_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not dash.is_public:
        enforce_permission(db, user, "dashboard", dash.id, "view", ip_address=get_client_ip(request))
    record_audit(
        db, user.organization_id, "dashboard_viewed", "dashboard", resource_id=dash.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request)
    )
    return _serialize_dashboard(db, dash, user)


@router.put("/{dashboard_id}")
def update_dashboard(
    dashboard_id: str,
    body: DashboardUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    ip = get_client_ip(request)
    _check_optimistic_concurrency(dash, body.expected_updated_at)

    if body.theme_id is not None and any(
        v is not None
        for v in (
            body.title,
            body.description,
            body.is_public,
            body.refresh_interval_sec,
            body.settings_json,
            body.allow_public_restricted,
        )
    ):
        enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=ip)
        get_theme_for_org(db, body.theme_id, user.organization_id)
        dash.theme_id = body.theme_id
    elif body.theme_id is not None:
        if not permission_resolver.resolve(db, user, "dashboard", dash.id, "change_theme").allowed:
            enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=ip)
        get_theme_for_org(db, body.theme_id, user.organization_id)
        dash.theme_id = body.theme_id
    else:
        enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=ip)

    if body.settings_json is not None:
        dash.settings_json = _sanitize_client_settings(body.settings_json)

    if body.allow_public_restricted is not None:
        _apply_public_override_change(
            db,
            user,
            dash,
            enable=bool(body.allow_public_restricted),
            reason=body.public_restricted_reason or body.public_override_reason or body.override_reason,
            ip_address=ip,
            operation="update",
        )

    if body.is_public is not None:
        enforce_permission(db, user, "dashboard", dash.id, "share", ip_address=ip)
        prev_pub = bool(dash.is_public)
        if body.is_public:
            _assert_dashboard_public_safe(db, user.organization_id, dash)
            if not dash.embed_token:
                dash.embed_token = secrets.token_urlsafe(24)
        dash.is_public = body.is_public
        if prev_pub != bool(body.is_public):
            record_audit(
                db,
                user.organization_id,
                "dashboard_published" if body.is_public else "dashboard_unpublished",
                "dashboard",
                status="success",
                user_id=user.id,
                username=user.username,
                resource_id=dash.id,
                ip_address=ip,
                before_state={"is_public": prev_pub},
                after_state={
                    "is_public": bool(body.is_public),
                    "allow_public_restricted": bool(dash.allow_public_restricted),
                },
                details={"reason": body.public_restricted_reason or body.public_override_reason or body.override_reason or ""},
                commit=False,
            )
    elif body.allow_public_restricted is False and dash.is_public:
        # Automatically unpublish if revoking override leaves restricted datasets exposed
        try:
            _assert_dashboard_public_safe(db, user.organization_id, dash)
        except HTTPException:
            dash.is_public = False
            record_audit(
                db,
                user.organization_id,
                "dashboard_unpublished",
                "dashboard",
                status="success",
                user_id=user.id,
                username=user.username,
                resource_id=dash.id,
                ip_address=ip,
                before_state={"is_public": True},
                after_state={"is_public": False, "allow_public_restricted": False},
                details={"reason": "Auto-unpublished after public_restricted_override revocation"},
                commit=False,
            )

    if body.title is not None:
        dash.title = body.title
    if body.description is not None:
        dash.description = body.description
    if body.refresh_interval_sec is not None:
        dash.refresh_interval_sec = body.refresh_interval_sec
    db.commit()
    db.refresh(dash)
    return {
        "status": "updated",
        "updated_at": dash.updated_at,
        "is_public": bool(dash.is_public),
        "allow_public_restricted": bool(dash.allow_public_restricted),
    }


@router.delete("/{dashboard_id}")
def delete_dashboard(
    dashboard_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "delete", ip_address=get_client_ip(request))
    db.delete(dash)
    cache_manager.invalidate_dashboard(dash.id)
    db.commit()
    return {"status": "deleted"}


@router.post("/{dashboard_id}/pages")
def add_dashboard_page(
    dashboard_id: str, body: PageCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "add_page").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit")
    order = db.query(DashboardPage).filter(DashboardPage.dashboard_id == dash.id).count()
    p = DashboardPage(dashboard_id=dash.id, title=body.title, page_order=order, is_drill_through=body.is_drill_through)
    db.add(p)
    db.flush()
    db.add(DashboardLayout(page_id=p.id, columns_count=12, layout_json=[]))
    db.commit()
    return {"id": p.id, "title": p.title, "page_order": p.page_order}


@router.put("/{dashboard_id}/layout")
def save_dashboard_layout(
    dashboard_id: str, body: LayoutSaveRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    _check_optimistic_concurrency(dash, body.expected_updated_at)
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "change_layout").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit")
    page, page_dash = get_page_for_org(db, body.page_id, user.organization_id)
    if page_dash.id != dash.id:
        raise HTTPException(status_code=400, detail="Page does not belong to dashboard")

    lay = db.query(DashboardLayout).filter(DashboardLayout.page_id == page.id).first()
    if not lay:
        lay = DashboardLayout(page_id=page.id)
        db.add(lay)
    lay.columns_count = body.columns_count
    lay.row_height = body.row_height
    lay.gap_px = body.gap_px
    lay.grid_enabled = body.grid_enabled
    lay.layout_json = body.items
    for item in body.items:
        wid = item.get("i")
        w = db.query(Widget).filter(Widget.id == wid, Widget.dashboard_id == dash.id).first()
        if w:
            w.layout_x = int(item.get("x", w.layout_x))
            w.layout_y = int(item.get("y", w.layout_y))
            w.layout_w = int(item.get("w", w.layout_w))
            w.layout_h = int(item.get("h", w.layout_h))
    db.commit()
    db.refresh(dash)
    return {"status": "layout_saved", "updated_at": dash.updated_at}


# ---------------- WIDGET CRUD + DUPLICATE + CHART SWITCHER ----------------
@router.post("/{dashboard_id}/widgets")
def create_widget(
    dashboard_id: str, body: WidgetCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    ip = get_client_ip(request)
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "add_widget").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=ip)
    if _is_explicit_deny(db, user, "widget", "*", "add", [("dashboard", dash.id)]):
        enforce_permission(db, user, "widget", "*", "add", [("dashboard", dash.id)], ip_address=ip)

    page, page_dash = get_page_for_org(db, body.page_id, user.organization_id)
    if page_dash.id != dash.id:
        raise HTTPException(status_code=400, detail="Page does not belong to dashboard")
    _enforce_widget_dataset_permissions(
        db, user, body.dataset_id, body.query_mode, body.sql_text, body.visual_spec, ip_address=ip
    )
    _enforce_widget_public_safety(
        db, user, dash, body.dataset_id, body.query_mode, body.sql_text, body.visual_spec
    )
    if body.chart_type not in ALL_30_CHART_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported chart_type: {body.chart_type}")

    w = Widget(
        dashboard_id=dash.id, page_id=page.id, title=body.title,
        description=body.description, chart_type=body.chart_type, dataset_id=body.dataset_id,
        layout_x=body.layout_x, layout_y=body.layout_y, layout_w=body.layout_w, layout_h=body.layout_h,
    )
    db.add(w)
    db.flush()
    db.add(WidgetConfig(
        widget_id=w.id, style_json=body.style, visualization_json=body.visualization,
        interactions_json=body.interactions, advanced_json={},
        visibility_rules_json=body.visibility_rules or {},
        label_overrides_json=body.label_overrides or {},
        table_settings_json=body.table_settings or {},
    ))
    db.add(WidgetQuery(
        widget_id=w.id, dataset_id=body.dataset_id, query_mode=body.query_mode,
        sql_text=body.sql_text, visual_spec_json=body.visual_spec,
    ))
    if body.drill_hierarchy or body.drill_rules or body.root_analysis_unit:
        db.add(WidgetDrillRule(
            widget_id=w.id, hierarchy_json=body.drill_hierarchy,
            level_rules_json=body.drill_rules, drill_through_page_id=body.drill_through_page_id,
            root_analysis_unit=body.root_analysis_unit,
        ))
    if body.dataset_id:
        if not db.query(DataLineage).filter(
            DataLineage.source_type == "dataset", DataLineage.source_id == body.dataset_id,
            DataLineage.target_type == "dashboard", DataLineage.target_id == dash.id,
        ).first():
            db.add(DataLineage(source_type="dataset", source_id=body.dataset_id, target_type="dashboard", target_id=dash.id))
    db.commit()
    return {"id": w.id, "title": w.title}


@router.put("/widgets/{widget_id}")
def update_widget(
    widget_id: str, body: WidgetUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    ip = get_client_ip(request)
    enforce_permission(db, user, "widget", w.id, "edit", parent_chain=parent_chain, ip_address=ip)

    eff_wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    eff_mode = body.query_mode or (eff_wq.query_mode if eff_wq else "visual")
    eff_ds = body.dataset_id if body.dataset_id is not None else w.dataset_id
    eff_spec = body.visual_spec_json if body.visual_spec_json is not None else (eff_wq.visual_spec_json if eff_wq else {})
    eff_sql = body.sql_text if body.sql_text is not None else (eff_wq.sql_text if eff_wq else None)
    if any(x is not None for x in (body.dataset_id, body.sql_text, body.visual_spec_json, body.query_mode)):
        _enforce_widget_dataset_permissions(db, user, eff_ds, eff_mode, eff_sql, eff_spec, ip_address=ip)
        _enforce_widget_public_safety(db, user, dash, eff_ds, eff_mode, eff_sql, eff_spec)

    if body.title is not None:
        w.title = body.title
    if body.description is not None:
        w.description = body.description
    if body.chart_type is not None:
        if body.chart_type not in ALL_30_CHART_TYPES:
            raise HTTPException(status_code=400, detail=f"Unsupported chart_type: {body.chart_type}")
        w.chart_type = body.chart_type
    if body.dataset_id is not None:
        w.dataset_id = body.dataset_id

    cfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    if cfg:
        if body.style_json is not None:
            cfg.style_json = body.style_json
        if body.visualization_json is not None:
            cfg.visualization_json = body.visualization_json
        if body.interactions_json is not None:
            cfg.interactions_json = body.interactions_json
        if body.advanced_json is not None:
            cfg.advanced_json = body.advanced_json
        if body.visibility_rules_json is not None:
            cfg.visibility_rules_json = body.visibility_rules_json
        if body.label_overrides_json is not None:
            cfg.label_overrides_json = body.label_overrides_json
        if body.table_settings_json is not None:
            cfg.table_settings_json = body.table_settings_json

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    if wq:
        if body.dataset_id is not None:
            wq.dataset_id = body.dataset_id
        if body.visual_spec_json is not None:
            wq.visual_spec_json = body.visual_spec_json
        if body.sql_text is not None:
            wq.sql_text = body.sql_text
        if body.query_mode is not None:
            wq.query_mode = body.query_mode

    if (
        body.drill_hierarchy is not None
        or body.drill_rules is not None
        or body.drill_through_page_id is not None
        or body.root_analysis_unit is not None
    ):
        wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
        if not wdr:
            wdr = WidgetDrillRule(widget_id=w.id)
            db.add(wdr)
        if body.drill_hierarchy is not None:
            wdr.hierarchy_json = body.drill_hierarchy
        if body.drill_rules is not None:
            wdr.level_rules_json = body.drill_rules
        if body.drill_through_page_id is not None:
            wdr.drill_through_page_id = body.drill_through_page_id
        if body.root_analysis_unit is not None:
            wdr.root_analysis_unit = body.root_analysis_unit or None

    cache_manager.invalidate_dashboard(dash.id)
    db.commit()
    return {"status": "updated"}


@router.delete("/widgets/{widget_id}")
def delete_widget(
    widget_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    ip = get_client_ip(request)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    if _is_explicit_deny(db, user, "dashboard", dash.id, "delete_widget"):
        enforce_permission(db, user, "dashboard", dash.id, "delete_widget", ip_address=ip)
    enforce_permission(db, user, "widget", w.id, "delete", parent_chain=parent_chain, ip_address=ip)
    db.delete(w)
    cache_manager.invalidate_dashboard(dash.id)
    db.commit()
    return {"status": "deleted"}


@router.post("/widgets/{widget_id}/duplicate")
def duplicate_widget(widget_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "add_widget").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit")
    nw = Widget(
        dashboard_id=dash.id, page_id=w.page_id, title=f"{w.title} (Copy)",
        description=w.description, chart_type=w.chart_type, dataset_id=w.dataset_id,
        layout_x=(w.layout_x + 1) % 8, layout_y=w.layout_y + w.layout_h,
        layout_w=w.layout_w, layout_h=w.layout_h,
    )
    db.add(nw)
    db.flush()
    cfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
    if cfg:
        db.add(WidgetConfig(
            widget_id=nw.id, style_json=cfg.style_json, visualization_json=cfg.visualization_json,
            interactions_json=cfg.interactions_json, advanced_json=cfg.advanced_json,
            visibility_rules_json=cfg.visibility_rules_json, label_overrides_json=cfg.label_overrides_json,
            table_settings_json=cfg.table_settings_json,
        ))
    if wq:
        db.add(WidgetQuery(widget_id=nw.id, dataset_id=wq.dataset_id, saved_query_id=wq.saved_query_id, query_mode=wq.query_mode, sql_text=wq.sql_text, visual_spec_json=wq.visual_spec_json, parameters_json=wq.parameters_json))
    if wdr:
        db.add(WidgetDrillRule(widget_id=nw.id, hierarchy_json=wdr.hierarchy_json, level_rules_json=wdr.level_rules_json, drill_through_page_id=wdr.drill_through_page_id, root_analysis_unit=wdr.root_analysis_unit))
    for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id == w.id).all():
        db.add(WidgetFilter(widget_id=nw.id, field_name=wf.field_name, filter_type=wf.filter_type, operator=wf.operator, value_json=wf.value_json, is_active=wf.is_active))
    db.commit()
    return {"id": nw.id, "title": nw.title}


@router.post("/widgets/{widget_id}/switch-chart")
def switch_widget_chart_type(
    widget_id: str, body: SwitchChartRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    if not permission_resolver.resolve(db, user, "widget", w.id, "change_chart_type", parent_chain).allowed:
        enforce_permission(db, user, "widget", w.id, "edit", parent_chain)

    target = body.target_chart_type
    if target not in ALL_30_CHART_TYPES:
        raise HTTPException(status_code=400, detail=f"Unknown chart type '{target}'")

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    spec = dict(wq.visual_spec_json) if wq else {}
    fields = db.query(DatasetField).filter(DatasetField.dataset_id == w.dataset_id).all() if w.dataset_id else []
    dim_fields = [f.field_name for f in fields if f.semantic_role in ("dimension", "time", "geo")]
    num_fields = [f.field_name for f in fields if f.semantic_role == "measure"]

    warnings: list[str] = []

    if target in ("kpi", "gauge", "progress"):
        if not spec.get("y_field"):
            if num_fields:
                spec["y_field"] = num_fields[0]
                spec.setdefault("aggregation", "SUM")
            else:
                spec["y_field"] = "*"
                spec["aggregation"] = "COUNT"
        if target in ("kpi", "gauge"):
            spec.pop("x_field", None)
    else:
        if not spec.get("x_field") and spec.get("columns"):
            cols = spec["columns"]
            spec["x_field"] = next((c for c in cols if c in dim_fields), cols[0] if cols else None)
            spec["y_field"] = next((c for c in cols if c in num_fields), num_fields[0] if num_fields else "*")
            spec["aggregation"] = "SUM" if spec["y_field"] != "*" else "COUNT"
        if not spec.get("x_field"):
            if dim_fields:
                spec["x_field"] = dim_fields[0]
            else:
                raise HTTPException(
                    status_code=422,
                    detail=f"Incompatible dataset structure for '{target}': requires at least one categorical or time dimension field.",
                )
        if not spec.get("y_field"):
            spec["y_field"] = num_fields[0] if num_fields else "*"
            spec.setdefault("aggregation", "SUM" if spec["y_field"] != "*" else "COUNT")

    if target in ("stacked_bar", "stacked_bar_100", "stacked_area", "heatmap", "pivot_table", "matrix", "sankey"):
        if not spec.get("series_field"):
            cand = [d for d in dim_fields if d != spec.get("x_field")]
            if cand:
                spec["series_field"] = cand[0]
            elif target == "sankey":
                raise HTTPException(
                    status_code=422,
                    detail="Sankey diagram requires two dimension fields (Source and Target) plus a numeric measure.",
                )
            else:
                warnings.append("No secondary series dimension selected; showing single-series grouping.")

    if target in ("combo", "bubble", "scatter") and not spec.get("secondary_y_field"):
        cand_num = [m for m in num_fields if m != spec.get("y_field")]
        if cand_num:
            spec["secondary_y_field"] = cand_num[0]
            spec.setdefault("secondary_aggregation", "SUM")
        elif target in ("bubble", "scatter"):
            warnings.append("Only one numeric measure available; mapped secondary axis to count/value.")

    if target == "candlestick":
        ohlc = {"open", "close", "low", "high"}
        col_set = {f.field_name.lower() for f in fields}
        if not ohlc.issubset(col_set):
            warnings.append("Dataset lacks native OHLC columns; rendering synthesized range candlestick from primary measure.")

    w.chart_type = target
    if wq:
        wq.visual_spec_json = spec
        if wq.query_mode == "visual" and spec.get("aggregation") == "RAW" and target != "table":
            spec["aggregation"] = "SUM"
            wq.visual_spec_json = spec
    cache_manager.invalidate_dashboard(dash.id)
    db.commit()

    return {
        "widget_id": w.id,
        "chart_type": w.chart_type,
        "visual_spec": spec,
        "warnings": warnings,
        "preserved": ["dataset_id", "style", "widget_filters", "drill_rules"],
    }


# ---------------- FILTERS ----------------
@router.post("/{dashboard_id}/filters")
def add_dashboard_filter(
    dashboard_id: str, body: FilterCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "manage_filters").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit")
    if body.dataset_id:
        get_dataset_for_org(db, body.dataset_id, user.organization_id)
    if body.page_id:
        p, pdash = get_page_for_org(db, body.page_id, user.organization_id)
        if pdash.id != dash.id:
            raise HTTPException(status_code=400, detail="Page does not belong to dashboard")

    df = DashboardFilter(
        dashboard_id=dash.id,
        page_id=body.page_id,
        scope=body.scope,
        name=body.name,
        field_name=body.field_name,
        dataset_id=body.dataset_id,
        filter_type=body.filter_type,
        operator=body.operator,
        default_value_json={"value": body.default_value} if body.default_value is not None else None,
        target_widget_ids=body.target_widget_ids,
        excluded_widget_ids=body.excluded_widget_ids,
        parent_filter_id=body.parent_filter_id,
        is_locked=body.is_locked,
    )
    db.add(df)
    db.commit()
    return {"id": df.id, "name": df.name}


@router.delete("/filters/{filter_id}")
def delete_dashboard_filter(filter_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = (
        db.query(DashboardFilter, Dashboard)
        .join(Dashboard, Dashboard.id == DashboardFilter.dashboard_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(DashboardFilter.id == filter_id, Workspace.organization_id == user.organization_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Filter not found")
    df, dash = row
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "manage_filters").allowed:
        enforce_permission(db, user, "dashboard", dash.id, "edit")
    db.delete(df)
    db.commit()
    return {"status": "deleted"}


@router.post("/widgets/{widget_id}/filters")
def add_widget_filter(
    widget_id: str, body: WidgetFilterCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    if not permission_resolver.resolve(db, user, "widget", w.id, "change_filter", parent_chain).allowed:
        enforce_permission(db, user, "widget", w.id, "edit", parent_chain)
    wf = WidgetFilter(
        widget_id=w.id, field_name=body.field_name, filter_type=body.filter_type,
        operator=body.operator, value_json={"value": body.value}, is_active=True,
    )
    db.add(wf)
    cache_manager.invalidate_dashboard(dash.id)
    db.commit()
    return {"id": wf.id}


@router.delete("/widget-filters/{wf_id}")
def delete_widget_filter(wf_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = (
        db.query(WidgetFilter, Widget, Dashboard)
        .join(Widget, Widget.id == WidgetFilter.widget_id)
        .join(Dashboard, Dashboard.id == Widget.dashboard_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(WidgetFilter.id == wf_id, Workspace.organization_id == user.organization_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Widget filter not found")
    wf, w, dash = row
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    if not permission_resolver.resolve(db, user, "widget", w.id, "change_filter", parent_chain).allowed:
        enforce_permission(db, user, "widget", w.id, "edit", parent_chain)
    cache_manager.invalidate_dashboard(dash.id)
    db.delete(wf)
    db.commit()
    return {"status": "deleted"}


# ---------------- WIDGET DATA EXECUTION ----------------
def _scope_composite_filter_for_widget(
    node: Optional[dict[str, Any]],
    df_meta: dict[str, DashboardFilter],
    widget: Widget,
) -> Optional[dict[str, Any]]:
    if not node or not isinstance(node, dict):
        return None
    if node.get("is_active") is False or node.get("enabled") is False:
        return None
    ch_key = "children" if isinstance(node.get("children"), list) else ("conditions" if isinstance(node.get("conditions"), list) else None)
    if ch_key:
        scoped_children = []
        for ch in node[ch_key]:
            sc_ch = _scope_composite_filter_for_widget(ch, df_meta, widget)
            if sc_ch is not None:
                scoped_children.append(sc_ch)
        if not scoped_children:
            return None
        return {**node, ch_key: scoped_children}
    fid = node.get("filter_id")
    meta = df_meta.get(fid) if fid else None
    if meta:
        if meta.scope == "dashboard" and meta.page_id and meta.page_id != widget.page_id:
            return None
        if meta.excluded_widget_ids and widget.id in meta.excluded_widget_ids:
            return None
        if meta.target_widget_ids and widget.id not in meta.target_widget_ids:
            return None
    return node


def _build_effective_widget_filters(
    db: Session,
    w: Widget,
    active_filters: list[dict[str, Any]],
    cross_filters: list[dict[str, Any]],
    drill_filters: list[dict[str, Any]],
    composite_filter: Optional[dict[str, Any]] = None,
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    dash_filters_db = db.query(DashboardFilter).filter(DashboardFilter.dashboard_id == w.dashboard_id).all()
    df_meta = {df.id: df for df in dash_filters_db}

    effective_filters: list[dict[str, Any]] = []
    for af in active_filters:
        fid = af.get("filter_id")
        meta = df_meta.get(fid) if fid else None
        if meta:
            if meta.scope == "dashboard" and meta.page_id and meta.page_id != w.page_id:
                continue
            if meta.excluded_widget_ids and w.id in meta.excluded_widget_ids:
                continue
            if meta.target_widget_ids and w.id not in meta.target_widget_ids:
                continue
        effective_filters.append(af)

    for cf in cross_filters:
        if cf.get("source_widget_id") != w.id:
            effective_filters.append(cf)

    for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id == w.id, WidgetFilter.is_active == True).all():
        val = wf.value_json.get("value") if isinstance(wf.value_json, dict) and "value" in wf.value_json else wf.value_json
        effective_filters.append({"field_name": wf.field_name, "operator": wf.operator, "value": val, "is_active": True})

    effective_filters.extend(drill_filters)
    scoped_comp = _scope_composite_filter_for_widget(composite_filter, df_meta, w)
    return effective_filters, scoped_comp


def _execute_single_widget(
    db: Session,
    user: User,
    w: Widget,
    active_filters: list[dict[str, Any]],
    cross_filters: list[dict[str, Any]],
    drill_stack: list[dict[str, Any]],
    use_cache: bool,
    ip_address: Optional[str] = None,
    bpmn_process_name: Optional[str] = None,
    bpmn_field_overrides: Optional[dict[str, Any]] = None,
    composite_filter: Optional[dict[str, Any]] = None,
    analysis_unit_override: Optional[str] = None,
    table_params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    parent_chain = [("dashboard", w.dashboard_id), ("dashboard_page", w.page_id)]
    enforce_permission(db, user, "widget", w.id, "view", parent_chain=parent_chain, ip_address=ip_address)

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    visual_spec_raw = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}

    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id)
        .first()
        if target_ds_id
        else None
    )
    if ds:
        ds_dec = permission_resolver.resolve(db, user, "dataset", ds.id, "view")
        if not ds_dec.allowed and ds_dec.reason.startswith("explicit_deny"):
            raise HTTPException(
                status_code=403,
                detail=f"Permission denied for dataset '{ds.name}' ({ds_dec.reason})",
            )

    raw_tbl_settings = (wcfg.table_settings_json if wcfg else None) or {}
    try:
        drill_info = resolve_drill_state(
            db,
            user,
            w,
            wdr,
            drill_stack,
            widget_default_analysis_unit=visual_spec_raw.get("analysis_unit"),
            table_settings=raw_tbl_settings,
        )
    except PermissionError as exc:
        record_audit(
            db, user.organization_id, "drill_down_denied", "drill_down", resource_id=w.id,
            status="denied", user_id=user.id, username=user.username, ip_address=ip_address,
            details={"reason": str(exc)}
        )
        raise HTTPException(status_code=403, detail=str(exc))

    if drill_stack:
        record_audit(
            db, user.organization_id, "drill_down", "widget", resource_id=w.id,
            status="success", user_id=user.id, username=user.username, ip_address=ip_address,
            details={"level": drill_info["level"], "stack": drill_stack}
        )

    effective_filters, scoped_comp = _build_effective_widget_filters(
        db,
        w,
        active_filters,
        cross_filters,
        drill_info["drill_filters"],
        composite_filter=composite_filter,
    )
    eff_unit = analysis_unit_override or drill_info.get("effective_analysis_unit") or "row"
    tbl_settings = drill_info.get("effective_table_settings") or raw_tbl_settings
    label_overrides = (wcfg.label_overrides_json if wcfg else None) or {}

    t0 = time.perf_counter()
    if wq and wq.query_mode == "sql" and wq.sql_text:
        res = execute_dataset_sql(
            db, user, wq.sql_text, dataset=ds,
            named_params=wq.parameters_json or {},
            filters=effective_filters,
            dashboard_id=w.dashboard_id, widget_id=w.id, use_cache=use_cache,
            enforce_dataset_rbac=True,
        )
    elif ds:
        sec_ctx = build_data_security_context(db, user, ds.id)
        visual_spec = dict(visual_spec_raw)
        if scoped_comp:
            visual_spec["composite_filter"] = scoped_comp
        is_bpmn_chart = drill_info["effective_chart_type"] == "bpmn"
        is_bpmn_raw = is_bpmn_chart and not drill_info["is_raw_level"]
        is_enterprise_table = (
            drill_info["effective_chart_type"] == "enterprise_table"
            or (
                drill_info["effective_chart_type"] == "table"
                and (
                    drill_info["is_raw_level"]
                    or not visual_spec.get("x_field")
                    or visual_spec.get("aggregation") in (None, "", "RAW", "NONE")
                    or tbl_settings.get("mode") == "enterprise_table"
                    or eff_unit == "process_type"
                )
            )
        )
        sec_bundle: dict[str, Any] = {}
        sql = ""
        params: list[Any] = []
        if not is_enterprise_table:
            sql, params, _ = build_visual_query_sql(
                db, ds, visual_spec, effective_filters, sec_ctx.rls_where_clauses, sec_ctx.rls_params,
                override_dimension=drill_info["effective_dimension"],
                raw_mode=drill_info["is_raw_level"] or is_bpmn_chart,
                user=user,
                enforce_join_rbac=True,
                security_bundle_out=sec_bundle,
                override_analysis_unit=eff_unit,
                override_case_id_field=drill_info.get("effective_case_id_field"),
            )
        eff_ctx: DataSecurityContext = sec_bundle.get("merged_sec_ctx") or sec_ctx
        combined_sec_hash = sec_bundle.get("combined_context_hash") or sec_ctx.context_hash
        joined_versions = sec_bundle.get("joined_versions") or []
        perm_hash = permission_resolver.get_permission_context_hash(db, user) + ":" + combined_sec_hash
        bpmn_meta_tokens: dict[str, Any] = {}
        if is_bpmn_raw:
            b_rule = load_active_bottleneck_rule(
                db, organization_id=user.organization_id, dataset_id=ds.id, process_name=bpmn_process_name
            )
            b_map = (
                db.query(ProcessDatasetMapping)
                .filter(
                    ProcessDatasetMapping.organization_id == user.organization_id,
                    ProcessDatasetMapping.dataset_id == ds.id,
                )
                .order_by(ProcessDatasetMapping.updated_at.desc())
                .first()
            )
            scope_candidates = [
                f"ds:{ds.id}|w:{w.id}|p:{bpmn_process_name or '*'}",
                f"ds:{ds.id}|w:{w.id}|p:*",
                f"ds:{ds.id}|w:*|p:{bpmn_process_name or '*'}",
                f"ds:{ds.id}|w:*|p:*",
            ]
            b_layouts = (
                db.query(BpmnLayoutConfig)
                .filter(
                    BpmnLayoutConfig.organization_id == user.organization_id,
                    BpmnLayoutConfig.scope_key.in_(scope_candidates),
                )
                .all()
            )
            b_procs = (
                db.query(ProcessDefinition)
                .filter(
                    ProcessDefinition.organization_id == user.organization_id,
                    ProcessDefinition.linked_dataset_id == ds.id,
                    ProcessDefinition.is_deleted == False,
                )
                .all()
            )
            b_proc_ids = [bp.id for bp in b_procs]
            b_vers = (
                db.query(ProcessVersion)
                .filter(ProcessVersion.process_id.in_(b_proc_ids))
                .all()
                if b_proc_ids
                else []
            )
            bpmn_meta_tokens = {
                "viz": wcfg.visualization_json if wcfg else None,
                "rule": f"{b_rule.id}:{b_rule.updated_at}" if b_rule else None,
                "mapping": f"{b_map.id}:{b_map.updated_at}" if b_map else None,
                "layouts": sorted(f"{bl.id}:{bl.updated_at}" for bl in b_layouts),
                "schematics": sorted(f"{bp.id}:{bp.active_version_id}:{bp.updated_at}" for bp in b_procs),
                "schematic_vers": sorted(f"{bv.id}:{bv.updated_at}" for bv in b_vers),
            }
        q_hash = cache_manager.hash_dict({
            "spec": visual_spec, "dim": drill_info["effective_dimension"],
            "raw": drill_info["is_raw_level"] or is_bpmn_chart, "chart": drill_info["effective_chart_type"],
            "analysis_unit": eff_unit,
            "is_ent_table": is_enterprise_table,
            "table_settings": tbl_settings if is_enterprise_table else None,
            "table_params": table_params if is_enterprise_table else None,
            "label_overrides": label_overrides,
            "joined_versions": joined_versions,
            "bpmn_process_name": bpmn_process_name if is_bpmn_raw else None,
            "bpmn_field_overrides": bpmn_field_overrides if is_bpmn_raw else None,
            "bpmn_meta": bpmn_meta_tokens if is_bpmn_raw else None,
        })
        f_hash = cache_manager.hash_dict({"flat": effective_filters, "comp": scoped_comp})
        cache_key = cache_manager.build_key(
            organization_id=user.organization_id, dataset_id=ds.id, data_version=ds.data_version,
            query_hash=q_hash, filter_hash=f_hash, permission_hash=perm_hash,
            dashboard_id=w.dashboard_id, widget_id=w.id,
        )
        cached = cache_manager.get(cache_key, db=db) if use_cache else None
        if cached is not None:
            res = {**cached, "cache_hit": True}
        else:
            if is_bpmn_raw:
                res = execute_bpmn_widget_sql(
                    db,
                    ds,
                    visual_spec,
                    wcfg.visualization_json if wcfg else {},
                    effective_filters,
                    sec_ctx.rls_where_clauses,
                    sec_ctx.rls_params,
                    user=user,
                    enforce_join_rbac=True,
                    process_name_override=bpmn_process_name,
                    field_overrides=bpmn_field_overrides,
                    widget_id=w.id,
                )
            elif is_enterprise_table:
                tp = dict(table_params or {})
                eff_ts_exec = dict(tbl_settings or {})
                if tp.get("hidden_columns"):
                    eff_ts_exec["hidden_columns"] = list(
                        dict.fromkeys(list(eff_ts_exec.get("hidden_columns") or []) + list(tp["hidden_columns"]))
                    )
                if tp.get("visible_columns"):
                    eff_ts_exec["visible_columns"] = list(tp["visible_columns"])
                res = execute_enterprise_table_query(
                    db,
                    ds,
                    user=user,
                    table_settings=eff_ts_exec,
                    visual_spec=visual_spec,
                    filters=effective_filters,
                    composite_filter=scoped_comp,
                    label_overrides=label_overrides,
                    analysis_unit=eff_unit,
                    page=int(tp.get("page") or 1),
                    page_size=int(tp.get("page_size") or tbl_settings.get("page_size") or visual_spec.get("limit") or 50),
                    sort_by=tp.get("sort_by"),
                    sort_dir=str(tp.get("sort_dir") or "DESC"),
                    sort_specs=tp.get("sort_specs"),
                    search=tp.get("search"),
                    column_filters=tp.get("column_filters"),
                    group_by=tp.get("group_by"),
                    group_path=tp.get("group_path"),
                    group_sort_by=tp.get("group_sort_by"),
                    group_sort_dir=str(tp.get("group_sort_dir") or "DESC"),
                    export_limit=tp.get("export_limit"),
                )
                res["cache_hit"] = False
                res["data_version"] = ds.data_version
            else:
                raw_res = warehouse.execute_query(sql, params)
                vis_cols, masked_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], eff_ctx)
                res = {
                    "columns": vis_cols,
                    "rows": masked_rows,
                    "row_count": len(masked_rows),
                    "execution_ms": raw_res["execution_ms"],
                    "cache_hit": False,
                    "data_version": ds.data_version,
                    "generated_sql": sql,
                    "analysis_unit": eff_unit,
                }
            if use_cache:
                cache_manager.set(
                    cache_key, res,
                    meta_info={
                        "organization_id": user.organization_id, "dashboard_id": w.dashboard_id,
                        "widget_id": w.id, "dataset_id": ds.id, "data_version": ds.data_version,
                        "permission_hash": perm_hash, "filter_hash": f_hash,
                    },
                    db=db,
                )
    else:
        res = {"columns": [], "rows": [], "row_count": 0, "execution_ms": 0.0, "cache_hit": False}

    load_ms = round((time.perf_counter() - t0) * 1000, 3)
    db.add(WidgetPerformanceLog(
        widget_id=w.id, dashboard_id=w.dashboard_id, user_id=user.id,
        load_ms=load_ms, cache_hit=res.get("cache_hit", False), rows_returned=res.get("row_count", 0),
    ))
    db.commit()

    return {
        "widget_id": w.id,
        "effective_chart_type": drill_info["effective_chart_type"],
        "drill": {
            "level": drill_info["level"],
            "breadcrumbs": drill_info["breadcrumbs"],
            "can_drill_down": drill_info["can_drill_down"],
            "effective_dimension": drill_info["effective_dimension"],
            "effective_analysis_unit": eff_unit,
            "canonical_analysis_unit": drill_info.get("canonical_analysis_unit"),
            "effective_table_settings": tbl_settings,
            "sync_filters": drill_info["sync_filters"],
            "drill_through_page_id": drill_info["drill_through_page_id"],
        },
        "freshness": {
            "status": ds.freshness_status if ds else "unknown",
            "last_refreshed_at": ds.last_refreshed_at if ds else None,
            "data_version": ds.data_version if ds else 1,
        },
        **res,
    }


@router.post("/widgets/{widget_id}/data")
def get_widget_data(
    widget_id: str,
    body: WidgetExecuteRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "widget_data",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 2,
        user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
        org_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 5,
    )
    w, _ = get_widget_for_org(db, widget_id, user.organization_id)
    try:
        return _execute_single_widget(
            db, user, w, body.active_filters, body.cross_filters, body.drill_stack,
            body.use_cache, ip_address=ip,
            bpmn_process_name=body.bpmn_process_name,
            bpmn_field_overrides=body.bpmn_field_overrides,
            composite_filter=body.composite_filter,
            analysis_unit_override=body.analysis_unit,
            table_params=body.table_params,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/widgets/{widget_id}/table")
def query_widget_enterprise_table(
    widget_id: str,
    body: WidgetTableRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "widget_data",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 2,
        user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
        org_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 5,
    )
    w, _ = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", w.dashboard_id), ("dashboard_page", w.page_id)]
    enforce_permission(db, user, "widget", w.id, "view", parent_chain=parent_chain, ip_address=ip)

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}

    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id)
        .first()
        if target_ds_id
        else None
    )
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset for table view")

    ds_dec = permission_resolver.resolve(db, user, "dataset", ds.id, "view")
    if not ds_dec.allowed and ds_dec.reason.startswith("explicit_deny"):
        raise HTTPException(status_code=403, detail=f"Permission denied for dataset '{ds.name}'")

    raw_tbl_settings = (wcfg.table_settings_json if wcfg else None) or {}
    try:
        drill_info = resolve_drill_state(
            db, user, w, wdr, body.drill_stack,
            widget_default_analysis_unit=visual_spec.get("analysis_unit"),
            table_settings=raw_tbl_settings,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    eff_filters, scoped_comp = _build_effective_widget_filters(
        db, w, body.active_filters, body.cross_filters, drill_info["drill_filters"], composite_filter=body.composite_filter
    )
    eff_unit = body.analysis_unit_override or body.analysis_unit or drill_info.get("effective_analysis_unit") or "row"
    eff_tbl_settings = drill_info.get("effective_table_settings") or raw_tbl_settings
    try:
        return execute_enterprise_table_query(
            db,
            ds,
            user=user,
            table_settings=eff_tbl_settings,
            visual_spec=visual_spec,
            filters=eff_filters,
            composite_filter=scoped_comp,
            label_overrides=(wcfg.label_overrides_json if wcfg else None) or {},
            analysis_unit=eff_unit,
            page=body.page,
            page_size=body.page_size,
            sort_by=body.sort_by,
            sort_dir=body.sort_dir,
            sort_specs=body.sort_specs,
            search=body.search,
            column_filters=body.column_filters,
            group_by=body.group_by,
            group_path=body.group_path,
            group_sort_by=body.group_sort_by,
            group_sort_dir=body.group_sort_dir,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/public/{embed_token}/widgets/{widget_id}/table")
def query_public_widget_enterprise_table(
    embed_token: str,
    widget_id: str,
    body: WidgetTableRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit("public_batch", ip=ip, ip_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN, window_seconds=60)
    row = (
        db.query(Dashboard, Workspace.organization_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Dashboard.embed_token == embed_token, Dashboard.is_public == True)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Shared dashboard not found or not public")
    dash, dash_org_id = row
    w = db.query(Widget).filter(Widget.id == widget_id, Widget.dashboard_id == dash.id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Widget not found")
    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = db.query(Dataset).filter(Dataset.id == target_ds_id, Dataset.organization_id == dash_org_id).first() if target_ds_id else None
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset")
    if not _has_verified_public_override(db, dash_org_id, dash):
        _assert_dataset_public_safe(db, dash_org_id, ds)
    raw_tbl_settings = (wcfg.table_settings_json if wcfg else None) or {}
    drill_info = resolve_drill_state(
        db, None, w, wdr, body.drill_stack,
        widget_default_analysis_unit=visual_spec.get("analysis_unit"),
        table_settings=raw_tbl_settings,
        public_mode=True,
    )
    eff_filters, scoped_comp = _build_effective_widget_filters(
        db, w, body.active_filters, body.cross_filters, drill_info["drill_filters"], composite_filter=body.composite_filter
    )
    eff_unit = body.analysis_unit_override or body.analysis_unit or drill_info.get("effective_analysis_unit") or "row"
    eff_tbl_settings = drill_info.get("effective_table_settings") or raw_tbl_settings
    return execute_enterprise_table_query(
        db,
        ds,
        public_mode=True,
        table_settings=eff_tbl_settings,
        visual_spec=visual_spec,
        filters=eff_filters,
        composite_filter=scoped_comp,
        label_overrides=(wcfg.label_overrides_json if wcfg else None) or {},
        analysis_unit=eff_unit,
        page=body.page,
        page_size=body.page_size,
        sort_by=body.sort_by,
        sort_dir=body.sort_dir,
        sort_specs=body.sort_specs,
        search=body.search,
        column_filters=body.column_filters,
        group_by=body.group_by,
        group_path=body.group_path,
        group_sort_by=body.group_sort_by,
        group_sort_dir=body.group_sort_dir,
    )


@router.post("/widgets/{widget_id}/drill-details")
def get_widget_drill_details(
    widget_id: str,
    body: WidgetDrillDetailsRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "widget_data",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 2,
        user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
        org_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 5,
    )
    w, _ = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", w.dashboard_id), ("dashboard_page", w.page_id)]
    enforce_permission(db, user, "widget", w.id, "view", parent_chain=parent_chain, ip_address=ip)

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wdr = db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id == w.id).first()
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id)
        .first()
        if target_ds_id
        else None
    )
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset for drill-down")

    ds_dec = permission_resolver.resolve(db, user, "dataset", ds.id, "view")
    if not ds_dec.allowed and ds_dec.reason.startswith("explicit_deny"):
        raise HTTPException(status_code=403, detail=f"Permission denied for dataset '{ds.name}' ({ds_dec.reason})")

    # Build effective filters respecting widget scope, cross-filters, and permanent widget filters
    dash_filters_db = db.query(DashboardFilter).filter(DashboardFilter.dashboard_id == w.dashboard_id).all()
    df_meta = {df.id: df for df in dash_filters_db}
    effective_filters: list[dict[str, Any]] = []
    for af in body.active_filters:
        fid = af.get("filter_id")
        meta = df_meta.get(fid) if fid else None
        if meta:
            if meta.scope == "dashboard" and meta.page_id and meta.page_id != w.page_id:
                continue
            if meta.excluded_widget_ids and w.id in meta.excluded_widget_ids:
                continue
            if meta.target_widget_ids and w.id not in meta.target_widget_ids:
                continue
        effective_filters.append(af)
    for cf in body.cross_filters:
        if cf.get("source_widget_id") != w.id:
            effective_filters.append(cf)
    for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id == w.id, WidgetFilter.is_active == True).all():
        val = wf.value_json.get("value") if isinstance(wf.value_json, dict) and "value" in wf.value_json else wf.value_json
        effective_filters.append({"field_name": wf.field_name, "operator": wf.operator, "value": val, "is_active": True})

    sec_ctx = build_data_security_context(db, user, ds.id)
    visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}
    if body.composite_filter:
        scoped_comp = _scope_composite_filter_for_widget(body.composite_filter, w.id, df_meta, w.page_id)
        if scoped_comp:
            visual_spec["composite_filter"] = scoped_comp
    eff_unit = (body.analysis_unit or visual_spec.get("analysis_unit") or "row").strip().lower()
    row_limit = max(10, min(int(body.limit or 100), 200))
    raw_spec = {**visual_spec, "limit": row_limit, "analysis_unit": eff_unit}

    # Determine breakdown dimension (requested > drill hierarchy > first non-metric string column)
    hierarchy = list(wdr.hierarchy_json or []) if wdr and isinstance(wdr.hierarchy_json, list) else []
    available_dims = [str(h.get("field")) for h in hierarchy if isinstance(h, dict) and h.get("field")]
    if not available_dims:
        ds_fields = db.query(DatasetField).filter(DatasetField.dataset_id == ds.id).all()
        for f in ds_fields:
            if f.semantic_type == "dimension" and f.data_type in {"string", "text", "varchar"}:
                available_dims.append(f.field_name)
    chosen_dim = body.breakdown_dimension if body.breakdown_dimension in available_dims else (available_dims[0] if available_dims else None)

    try:
        # 1. Raw underlying records (RBAC + RLS + CLS enforced)
        raw_bundle: dict[str, Any] = {}
        raw_sql, raw_params, _ = build_visual_query_sql(
            db, ds, raw_spec, effective_filters, sec_ctx.rls_where_clauses, sec_ctx.rls_params,
            raw_mode=True, override_analysis_unit=eff_unit, user=user, enforce_join_rbac=True,
            security_bundle_out=raw_bundle,
        )
        raw_eff_ctx: DataSecurityContext = raw_bundle.get("merged_sec_ctx") or sec_ctx
        raw_res = warehouse.execute_query(raw_sql, raw_params, limit=row_limit)
        vis_cols, masked_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], raw_eff_ctx)

        # 2. Dimensional breakdown for KPI/Gauge widgets
        breakdown_rows: list[dict[str, Any]] = []
        breakdown_cols: list[str] = []
        if chosen_dim and not visual_spec.get("multi_source_agg"):
            bd_bundle: dict[str, Any] = {}
            bd_spec = {**visual_spec, "dimension": chosen_dim, "limit": 25}
            bd_sql, bd_params, _ = build_visual_query_sql(
                db, ds, bd_spec, effective_filters, sec_ctx.rls_where_clauses, sec_ctx.rls_params,
                override_dimension=chosen_dim, override_analysis_unit=eff_unit, raw_mode=False, user=user,
                enforce_join_rbac=True, security_bundle_out=bd_bundle,
            )
            bd_eff_ctx: DataSecurityContext = bd_bundle.get("merged_sec_ctx") or sec_ctx
            bd_raw = warehouse.execute_query(bd_sql, bd_params, limit=25)
            breakdown_cols, breakdown_rows = apply_cls_and_masking(bd_raw["columns"], bd_raw["rows"], bd_eff_ctx)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    record_audit(
        db, user.organization_id, "kpi_drill_details", "widget", resource_id=w.id,
        status="success", user_id=user.id, username=user.username, ip_address=ip,
        details={"dimension": chosen_dim, "rows": len(masked_rows)},
    )

    return {
        "widget_id": w.id,
        "title": w.title,
        "formula": visual_spec.get("formula"),
        "drill_through_page_id": wdr.drill_through_page_id if wdr else None,
        "available_dimensions": available_dims,
        "breakdown_dimension": chosen_dim,
        "breakdown_columns": breakdown_cols,
        "breakdown_rows": breakdown_rows,
        "columns": vis_cols,
        "rows": masked_rows,
        "row_count": len(masked_rows),
    }


@router.put("/widgets/{widget_id}/bpmn-mapping")
def save_widget_bpmn_mapping(
    widget_id: str,
    body: PutWidgetBpmnMappingRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persists manual BPMN widget column mapping & display settings to WidgetQuery + WidgetConfig cleanly."""
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    ip = get_client_ip(request)
    enforce_permission(db, user, "widget", w.id, "edit", parent_chain=parent_chain, ip_address=ip)

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id)
        .first()
        if target_ds_id
        else None
    )
    if not ds:
        raise HTTPException(status_code=400, detail="ویجت به منبع داده متصل نیست.")

    sec_ctx = build_data_security_context(db, user, ds.id)
    cols_meta_raw = warehouse.describe_table(ds.warehouse_table)
    ds_fields = {f.field_name: (f.display_name or f.field_name) for f in db.query(DatasetField).filter(DatasetField.dataset_id == ds.id).all()}
    avail_cols = [c["column_name"] for c in cols_meta_raw if c.get("column_name") and c["column_name"] not in sec_ctx.hidden_columns]
    cols_meta = [
        {**c, "display_name": ds_fields.get(c["column_name"], c["column_name"])}
        for c in cols_meta_raw
        if c.get("column_name") in avail_cols
    ]

    existing_spec = dict(wq.visual_spec_json or {}) if wq else {}
    existing_viz = dict(wcfg.visualization_json or {}) if wcfg else {}
    prev_bpmn = {} if body.replace_all else {**dict(existing_viz.get("bpmn_config") or {}), **dict(existing_spec.get("bpmn_config") or {})}

    # Accept both {"mapping": {...}} and flat top-level keys seamlessly
    input_mapping: dict[str, Any] = {**(body.model_extra or {}), **(body.mapping or {})}

    # Resolve current effective defaults first unless replace_all, then apply user edits cleanly without wiping untouched fields
    ds_map = _saved_dataset_mapping_to_bpmn_cfg(db, user.organization_id, ds.id)
    merged_candidate = {} if body.replace_all else {**ds_map, **prev_bpmn}
    for k, v in input_mapping.items():
        merged_candidate[k] = None if v in ("", "__NONE__") else v

    # Keep alias pairs strictly synchronized with explicit user edits (including explicit None clears!)
    alias_pairs = (
        ("sla_field", "standard_time_field"),
        ("assignee_role_field", "org_post_field"),
        ("department_field", "office_field"),
    )
    for leg_k, can_k in alias_pairs:
        if leg_k in input_mapping and can_k not in input_mapping:
            merged_candidate[can_k] = merged_candidate[leg_k]
        elif can_k in input_mapping and leg_k not in input_mapping:
            merged_candidate[leg_k] = merged_candidate[can_k]

    if not merged_candidate.get("step_field") and not body.replace_all:
        # Check whether user explicitly passed step_field=None vs omitted it
        if "step_field" not in input_mapping:
            eff_cur = resolve_effective_bpmn_config(existing_spec, existing_viz, avail_cols, cols_meta, dataset_mapping=ds_map)
            if eff_cur.get("step_field"):
                merged_candidate["step_field"] = eff_cur["step_field"]

    try:
        validated = validate_bpmn_mapping_for_widget(avail_cols, cols_meta, merged_candidate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    now_iso = datetime.now(timezone.utc).isoformat()
    validated["user_confirmed"] = True
    validated["mapping_updated_at"] = now_iso
    validated["updated_by"] = user.username

    if wq:
        new_spec = dict(wq.visual_spec_json or {})
        new_spec["bpmn_config"] = validated
        if validated.get("step_field"):
            new_spec["x_field"] = validated["step_field"]
            new_spec["dimension"] = validated["step_field"]
        if validated.get("wait_field"):
            new_spec["y_field"] = validated["wait_field"]
            new_spec["measure"] = validated["wait_field"]
        wq.visual_spec_json = new_spec

    if wcfg:
        new_viz = dict(wcfg.visualization_json or {})
        new_viz["bpmn_config"] = validated
        wcfg.visualization_json = new_viz

    cache_manager.invalidate_dashboard(dash.id)
    db.commit()

    record_audit(
        db,
        user.organization_id,
        "widget_bpmn_mapping_saved",
        "widget",
        resource_id=w.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        details={"dataset_id": ds.id, "step_field": validated.get("step_field"), "process_field": validated.get("process_field")},
    )
    resolved = resolve_effective_bpmn_config(
        dict(wq.visual_spec_json or {}) if wq else existing_spec,
        dict(wcfg.visualization_json or {}) if wcfg else existing_viz,
        avail_cols,
        cols_meta,
        dataset_mapping=ds_map,
    )
    return {
        "widget_id": w.id,
        "dataset_id": ds.id,
        "mapping": resolved,
        "mapping_updated_at": now_iso,
        "updated_by": user.username,
    }


@router.post("/widgets/{widget_id}/bpmn-drill")
def get_widget_bpmn_step_drill(
    widget_id: str,
    body: BpmnDrillRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "widget_data",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 2,
        user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
        org_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 5,
    )
    w, _ = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", w.dashboard_id), ("dashboard_page", w.page_id)]
    enforce_permission(db, user, "widget", w.id, "view", parent_chain=parent_chain, ip_address=ip)

    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id)
        .first()
        if target_ds_id
        else None
    )
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset for BPMN drill-down")

    ds_dec = permission_resolver.resolve(db, user, "dataset", ds.id, "view")
    if not ds_dec.allowed and ds_dec.reason.startswith("explicit_deny"):
        raise HTTPException(status_code=403, detail=f"Permission denied for dataset '{ds.name}' ({ds_dec.reason})")
    d_raw_ds = permission_resolver.resolve(
        db, user, "drill_down", ds.id, "view_raw_records", parent_chain=[("dataset", ds.id)]
    )
    d_raw_w = permission_resolver.resolve(
        db, user, "drill_down", w.id, "view_raw_records", parent_chain=parent_chain + [("widget", w.id)]
    )
    if (not d_raw_ds.allowed and d_raw_ds.reason.startswith("explicit_deny")) or (
        not d_raw_w.allowed and d_raw_w.reason.startswith("explicit_deny")
    ):
        raise HTTPException(status_code=403, detail="Access denied: raw record drill-down is explicitly denied")

    dash_filters_db = db.query(DashboardFilter).filter(DashboardFilter.dashboard_id == w.dashboard_id).all()
    df_meta = {df.id: df for df in dash_filters_db}
    effective_filters: list[dict[str, Any]] = []
    for af in body.active_filters:
        fid = af.get("filter_id")
        meta = df_meta.get(fid) if fid else None
        if meta:
            if meta.scope == "dashboard" and meta.page_id and meta.page_id != w.page_id:
                continue
            if meta.excluded_widget_ids and w.id in meta.excluded_widget_ids:
                continue
            if meta.target_widget_ids and w.id not in meta.target_widget_ids:
                continue
        effective_filters.append(af)
    for cf in body.cross_filters:
        if cf.get("source_widget_id") != w.id:
            effective_filters.append(cf)
    for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id == w.id, WidgetFilter.is_active == True).all():
        val = wf.value_json.get("value") if isinstance(wf.value_json, dict) and "value" in wf.value_json else wf.value_json
        effective_filters.append({"field_name": wf.field_name, "operator": wf.operator, "value": val, "is_active": True})

    sec_ctx = build_data_security_context(db, user, ds.id)
    visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}
    try:
        drill_res = execute_bpmn_step_drill(
            db,
            ds,
            visual_spec,
            wcfg.visualization_json if wcfg else {},
            effective_filters,
            sec_ctx.rls_where_clauses,
            sec_ctx.rls_params,
            step_name=body.step_name,
            from_step=body.from_step,
            to_step=body.to_step,
            object_id=body.object_id,
            sla_status=body.sla_status,
            status_filter=body.status_filter,
            process_name=body.process_name,
            assignee_name=body.assignee_name,
            pending_only=body.pending_only,
            search=body.search,
            limit=body.limit,
            offset=body.offset,
            field_overrides=body.field_overrides,
            usage_mode=body.usage_mode,
            usage_date_col=body.usage_date_col,
            usage_month_col=body.usage_month_col,
            usage_year_col=body.usage_year_col,
            usage_calendar=body.usage_calendar,
            user=user,
            enforce_join_rbac=True,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    record_audit(
        db, user.organization_id, "bpmn_drill_step", "widget", resource_id=w.id,
        status="success", user_id=user.id, username=user.username, ip_address=ip,
        details={
            "step_name": body.step_name,
            "from_step": body.from_step,
            "to_step": body.to_step,
            "object_id": body.object_id,
            "process_name": body.process_name,
            "items": drill_res.get("total_items", 0),
        },
    )
    return drill_res


@router.post("/widgets/{widget_id}/bpmn-drill/export")
def export_widget_bpmn_step_drill(
    widget_id: str,
    body: BpmnDrillRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "widget_data", ip=ip, user_id=user.id, org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN, user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
    )
    w, _ = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", w.dashboard_id), ("dashboard_page", w.page_id)]
    enforce_permission(db, user, "widget", w.id, "export", parent_chain=parent_chain, ip_address=ip)
    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = db.query(Dataset).filter(Dataset.id == target_ds_id, Dataset.organization_id == user.organization_id).first() if target_ds_id else None
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset for BPMN export")
    enforce_permission(db, user, "dataset", ds.id, "view", ip_address=ip)
    d_raw_ds = permission_resolver.resolve(
        db, user, "drill_down", ds.id, "view_raw_records", parent_chain=[("dataset", ds.id)]
    )
    d_raw_w = permission_resolver.resolve(
        db, user, "drill_down", w.id, "view_raw_records", parent_chain=parent_chain + [("widget", w.id)]
    )
    if (not d_raw_ds.allowed and d_raw_ds.reason.startswith("explicit_deny")) or (
        not d_raw_w.allowed and d_raw_w.reason.startswith("explicit_deny")
    ):
        raise HTTPException(status_code=403, detail="Access denied: raw record drill-down is explicitly denied")

    dash_filters_db = db.query(DashboardFilter).filter(DashboardFilter.dashboard_id == w.dashboard_id).all()
    df_meta = {df.id: df for df in dash_filters_db}
    effective_filters: list[dict[str, Any]] = []
    for af in body.active_filters or []:
        fid = af.get("filter_id")
        meta = df_meta.get(fid) if fid else None
        if meta:
            if meta.scope == "dashboard" and meta.page_id and meta.page_id != w.page_id:
                continue
            if meta.excluded_widget_ids and w.id in meta.excluded_widget_ids:
                continue
            if meta.target_widget_ids and w.id not in meta.target_widget_ids:
                continue
        effective_filters.append(af)
    for cf in body.cross_filters or []:
        if cf.get("source_widget_id") != w.id:
            effective_filters.append(cf)
    for wf in db.query(WidgetFilter).filter(WidgetFilter.widget_id == w.id, WidgetFilter.is_active == True).all():
        val = wf.value_json.get("value") if isinstance(wf.value_json, dict) and "value" in wf.value_json else wf.value_json
        effective_filters.append({"field_name": wf.field_name, "operator": wf.operator, "value": val, "is_active": True})

    sec_ctx = build_data_security_context(db, user, ds.id)
    visual_spec = dict(wq.visual_spec_json) if wq and isinstance(wq.visual_spec_json, dict) else {}
    drill_res = execute_bpmn_step_drill(
        db,
        ds,
        visual_spec,
        wcfg.visualization_json if wcfg else {},
        effective_filters,
        sec_ctx.rls_where_clauses,
        sec_ctx.rls_params,
        step_name=body.step_name,
        from_step=body.from_step,
        to_step=body.to_step,
        object_id=body.object_id,
        sla_status=body.sla_status,
        status_filter=body.status_filter,
        process_name=body.process_name,
        assignee_name=body.assignee_name,
        pending_only=body.pending_only,
        search=body.search,
        limit=500,
        offset=0,
        field_overrides=body.field_overrides,
        user=user,
        enforce_join_rbac=True,
    )

    def _safe_cell(val: Any) -> Any:
        if isinstance(val, str) and val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
            return f"'{val}"
        return val

    step_sum = drill_res.get("step_summary") or {}
    summary_cols = list(step_sum.keys()) or ["drillMode"]
    summary_rows = [{k: _safe_cell(v) for k, v in step_sum.items()}] if step_sum else [{"drillMode": drill_res.get("drill_mode") or "step"}]
    assignee_rows = [
        {k: _safe_cell(v) for k, v in a.items()} for a in (drill_res.get("assignees") or [])
    ]
    item_rows = [
        {
            "requestId": _safe_cell(it.get("requestId")),
            "stepName": _safe_cell(it.get("stepName")),
            "requestTitle": _safe_cell(it.get("requestTitle")),
            "assigneeName": _safe_cell(it.get("assigneeName")),
            "assigneeRole": _safe_cell(it.get("assigneeRole")),
            "department": _safe_cell(it.get("department")),
            "waitHours": it.get("waitHours"),
            "slaHours": it.get("slaHours"),
            "status": _safe_cell(it.get("status")),
            "enteredAt": _safe_cell(it.get("enteredAt")),
        }
        for it in (drill_res.get("items") or [])
    ]

    drill_label = body.step_name or (f"{body.from_step}->{body.to_step}" if body.from_step and body.to_step else (body.object_id or "Trace"))
    xlsx_bytes = export_to_excel_bytes(
        f"BPMN Cartable - {drill_label}",
        [
            {"name": "Step_Summary", "columns": summary_cols, "rows": summary_rows},
            {
                "name": "Assignees",
                "columns": ["assigneeName", "assigneeRole", "pendingCount", "totalCount", "avgWaitHours", "maxWaitHours", "overdueCount"],
                "rows": assignee_rows,
            },
            {
                "name": "Requests",
                "columns": ["requestId", "stepName", "requestTitle", "assigneeName", "assigneeRole", "department", "waitHours", "slaHours", "status", "enteredAt"],
                "rows": item_rows,
            },
        ],
    )
    record_audit(
        db, user.organization_id, "bpmn_drill_exported", "widget", resource_id=w.id,
        user_id=user.id, username=user.username, ip_address=ip,
        details={"step_name": body.step_name, "from_step": body.from_step, "to_step": body.to_step, "object_id": body.object_id, "exported_items": len(item_rows)},
    )
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="bpmn_cartable_drill.xlsx"'},
    )


@router.post("/public/{embed_token}/widgets/{widget_id}/bpmn-drill")
def get_public_widget_bpmn_step_drill(
    embed_token: str,
    widget_id: str,
    body: BpmnDrillRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "public_batch", ip=ip, ip_limit=settings.RATE_LIMIT_PUBLIC_PER_MIN, window_seconds=60
    )
    row = (
        db.query(Dashboard, Workspace.organization_id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Dashboard.embed_token == embed_token, Dashboard.is_public == True)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Shared dashboard not found or not public")
    dash, dash_org_id = row
    _assert_dashboard_public_safe(db, dash_org_id, dash)
    override_verified = _has_verified_public_override(db, dash_org_id, dash)

    w = db.query(Widget).filter(Widget.id == widget_id, Widget.dashboard_id == dash.id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Widget not found in shared dashboard")
    wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    target_ds_id = wq.dataset_id if wq and wq.dataset_id else w.dataset_id
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == target_ds_id, Dataset.organization_id == dash_org_id)
        .first()
        if target_ds_id
        else None
    )
    if not ds:
        raise HTTPException(status_code=400, detail="Widget has no underlying dataset")
    if not override_verified:
        _assert_dataset_public_safe(db, dash_org_id, ds)

    eff_filters = list(body.active_filters or [])
    for cf in body.cross_filters or []:
        if cf.get("source_widget_id") != w.id:
            eff_filters.append(cf)

    try:
        return execute_bpmn_step_drill(
            db,
            ds,
            wq.visual_spec_json or {} if wq else {},
            wcfg.visualization_json if wcfg else {},
            eff_filters,
            [],
            [],
            step_name=body.step_name,
            from_step=body.from_step,
            to_step=body.to_step,
            object_id=body.object_id,
            sla_status=body.sla_status,
            status_filter=body.status_filter,
            process_name=body.process_name,
            assignee_name=body.assignee_name,
            pending_only=body.pending_only,
            search=body.search,
            limit=body.limit,
            offset=body.offset,
            field_overrides=body.field_overrides,
            public_mode=True,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dashboard_id}/execute-batch")
def execute_dashboard_batch(
    dashboard_id: str,
    body: BatchExecuteRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "dash_batch",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 2,
        user_limit=settings.RATE_LIMIT_WIDGET_PER_MIN,
        org_limit=settings.RATE_LIMIT_WIDGET_PER_MIN * 5,
    )
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not dash.is_public:
        enforce_permission(db, user, "dashboard", dash.id, "view", ip_address=ip)

    t0 = time.perf_counter()
    wq = db.query(Widget).filter(Widget.dashboard_id == dash.id)
    if body.page_id:
        wq = wq.filter(Widget.page_id == body.page_id)
    widgets = wq.all()

    results: dict[str, Any] = {}
    hits = 0
    misses = 0
    for w in widgets:
        parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
        if not permission_resolver.resolve(db, user, "widget", w.id, "view", parent_chain).allowed:
            continue
        try:
            d_stack = body.drill_states.get(w.id, [])
            r = _execute_single_widget(
                db, user, w, body.active_filters, body.cross_filters, d_stack,
                body.use_cache, ip_address=get_client_ip(request),
                bpmn_process_name=(body.bpmn_process_map or {}).get(w.id),
                bpmn_field_overrides=(body.bpmn_field_overrides_map or {}).get(w.id),
                composite_filter=body.composite_filter,
                analysis_unit_override=(body.widget_analysis_units or {}).get(w.id),
                table_params=(body.widget_table_params or {}).get(w.id),
            )
            results[w.id] = r
            if r.get("cache_hit"):
                hits += 1
            else:
                misses += 1
        except Exception as exc:
            results[w.id] = {"widget_id": w.id, "error": str(exc), "columns": [], "rows": []}

    total_ms = round((time.perf_counter() - t0) * 1000, 3)
    db.add(DashboardPerformanceLog(
        dashboard_id=dash.id, user_id=user.id, load_ms=total_ms,
        widget_count=len(results), cache_hits=hits, cache_misses=misses,
    ))
    db.commit()
    return {"dashboard_id": dash.id, "load_ms": total_ms, "cache_hits": hits, "cache_misses": misses, "widgets": results}


# ---------------- DASHBOARD STATE ENGINE ----------------
@router.get("/{dashboard_id}/state")
def get_dashboard_state(dashboard_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not dash.is_public:
        enforce_permission(db, user, "dashboard", dash.id, "view")
    st = db.query(DashboardState).filter(
        DashboardState.dashboard_id == dash.id, DashboardState.user_id == user.id
    ).first()
    if not st:
        return {"active_page_id": None, "filter_state": {}, "drill_state": {}, "widget_overrides": {}}
    return {
        "active_page_id": st.active_page_id,
        "filter_state": st.filter_state_json,
        "drill_state": st.drill_state_json,
        "widget_overrides": st.widget_overrides_json,
    }


@router.put("/{dashboard_id}/state")
def save_dashboard_state(
    dashboard_id: str, body: StateSaveRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not dash.is_public:
        enforce_permission(db, user, "dashboard", dash.id, "view")
    st = db.query(DashboardState).filter(
        DashboardState.dashboard_id == dash.id, DashboardState.user_id == user.id
    ).first()
    if not st:
        st = DashboardState(dashboard_id=dash.id, user_id=user.id)
        db.add(st)
    st.active_page_id = body.active_page_id
    st.filter_state_json = body.filter_state
    st.drill_state_json = body.drill_state
    st.widget_overrides_json = body.widget_overrides
    db.commit()
    return {"status": "state_saved"}


# ---------------- VERSIONING, COMMENTS, TEMPLATES & SHARING ----------------
@router.get("/{dashboard_id}/versions")
def list_versions(dashboard_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "view")
    vers = db.query(DashboardVersion).filter(DashboardVersion.dashboard_id == dash.id).order_by(DashboardVersion.version_number.desc()).all()
    return [{"id": v.id, "version_number": v.version_number, "label": v.label, "created_at": v.created_at} for v in vers]


@router.post("/{dashboard_id}/versions")
def create_version(
    dashboard_id: str, body: dict[str, str], user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "edit")
    snap = _serialize_dashboard(db, dash, user)
    latest = db.query(DashboardVersion).filter(DashboardVersion.dashboard_id == dash.id).order_by(DashboardVersion.version_number.desc()).first()
    next_num = (latest.version_number + 1) if latest else 1
    v = DashboardVersion(
        dashboard_id=dash.id, version_number=next_num,
        label=body.get("label", f"Snapshot v{next_num}"), snapshot_json=snap, created_by=user.id,
    )
    db.add(v)
    db.commit()
    return {"id": v.id, "version_number": v.version_number, "label": v.label}


@router.post("/{dashboard_id}/versions/{version_id}/restore")
def restore_version(
    dashboard_id: str, version_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "edit")
    ver = (
        db.query(DashboardVersion)
        .filter(DashboardVersion.id == version_id, DashboardVersion.dashboard_id == dash.id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="Version snapshot not found")
    snap = ver.snapshot_json or {}
    if snap.get("title"):
        dash.title = snap["title"]
    if snap.get("description") is not None:
        dash.description = snap["description"]
    if snap.get("theme_id"):
        dash.theme_id = snap["theme_id"]

    # Restore widget layouts and configs present in snapshot
    snap_widgets = {w["id"]: w for w in (snap.get("widgets") or []) if w.get("id")}
    for w in db.query(Widget).filter(Widget.dashboard_id == dash.id).all():
        sw = snap_widgets.get(w.id)
        if not sw:
            continue
        w.title = sw.get("title", w.title)
        w.chart_type = sw.get("chart_type", w.chart_type)
        lay = sw.get("layout") or {}
        w.layout_x = int(lay.get("x", w.layout_x))
        w.layout_y = int(lay.get("y", w.layout_y))
        w.layout_w = int(lay.get("w", w.layout_w))
        w.layout_h = int(lay.get("h", w.layout_h))
        cfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
        if cfg and sw.get("config"):
            cfg.style_json = sw["config"].get("style", cfg.style_json)
            cfg.visualization_json = sw["config"].get("visualization", cfg.visualization_json)
    cache_manager.invalidate_dashboard(dash.id)
    db.commit()
    return {"status": "restored", "version_number": ver.version_number}


@router.get("/{dashboard_id}/comments")
def list_comments(dashboard_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "view")
    rows = db.query(DashboardComment).filter(DashboardComment.dashboard_id == dash.id).order_by(DashboardComment.created_at.desc()).all()
    return [{"id": c.id, "widget_id": c.widget_id, "author_name": c.author_name, "content": c.content, "created_at": c.created_at} for c in rows]


@router.post("/{dashboard_id}/comments")
def add_comment(
    dashboard_id: str, body: dict[str, Optional[str]], user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "view")
    c = DashboardComment(
        dashboard_id=dash.id, widget_id=body.get("widget_id"),
        user_id=user.id, author_name=user.profile.full_name if user.profile else user.username,
        content=body.get("content", ""),
    )
    db.add(c)
    db.commit()
    return {"id": c.id, "author_name": c.author_name, "content": c.content, "created_at": c.created_at}


@router.post("/{dashboard_id}/share")
def generate_share_link(
    dashboard_id: str,
    request: Request,
    body: Optional[ShareDashboardBody] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "share", ip_address=ip)
    if body and body.allow_public_restricted is not None:
        _apply_public_override_change(
            db,
            user,
            dash,
            enable=bool(body.allow_public_restricted),
            reason=body.public_restricted_reason or body.public_override_reason or body.override_reason or body.reason,
            ip_address=ip,
            operation="publish",
        )
    _assert_dashboard_public_safe(db, user.organization_id, dash)
    prev_pub = bool(dash.is_public)
    if not dash.embed_token:
        dash.embed_token = secrets.token_urlsafe(24)
    dash.is_public = True
    record_audit(
        db,
        user.organization_id,
        "dashboard_published",
        "dashboard",
        status="success",
        user_id=user.id,
        username=user.username,
        resource_id=dash.id,
        ip_address=ip,
        before_state={"is_public": prev_pub},
        after_state={"is_public": True, "allow_public_restricted": bool(dash.allow_public_restricted)},
        details={"reason": (body.reason or body.public_restricted_reason or body.public_override_reason or body.override_reason or "") if body else ""},
        commit=False,
    )
    db.commit()
    return {
        "embed_token": dash.embed_token,
        "is_public": dash.is_public,
        "allow_public_restricted": bool(dash.allow_public_restricted),
    }


@router.post("/{dashboard_id}/unshare")
def unshare_dashboard(
    dashboard_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "share", ip_address=ip)
    prev_pub = bool(dash.is_public)
    dash.is_public = False
    record_audit(
        db,
        user.organization_id,
        "dashboard_unpublished",
        "dashboard",
        status="success",
        user_id=user.id,
        username=user.username,
        resource_id=dash.id,
        ip_address=ip,
        before_state={"is_public": prev_pub},
        after_state={"is_public": False, "allow_public_restricted": bool(dash.allow_public_restricted)},
        details={"operation": "unshare"},
        commit=False,
    )
    db.commit()
    return {"is_public": False}


@router.put("/{dashboard_id}/public-override")
def set_public_override(
    dashboard_id: str,
    body: PublicOverrideBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    _apply_public_override_change(
        db,
        user,
        dash,
        enable=bool(body.allow_public_restricted),
        reason=body.reason,
        ip_address=ip,
        operation="public_override_endpoint",
    )
    if not body.allow_public_restricted and dash.is_public:
        try:
            _assert_dashboard_public_safe(db, user.organization_id, dash)
        except HTTPException:
            dash.is_public = False
            record_audit(
                db,
                user.organization_id,
                "dashboard_unpublished",
                "dashboard",
                status="success",
                user_id=user.id,
                username=user.username,
                resource_id=dash.id,
                ip_address=ip,
                before_state={"is_public": True},
                after_state={"is_public": False, "allow_public_restricted": False},
                details={"reason": "Auto-unpublished after public_restricted_override revocation"},
                commit=False,
            )
    db.commit()
    db.refresh(dash)
    return {
        "dashboard_id": dash.id,
        "allow_public_restricted": bool(dash.allow_public_restricted),
        "public_restricted_reason": dash.public_restricted_reason,
        "public_restricted_by": dash.public_restricted_by,
        "public_restricted_at": dash.public_restricted_at,
        "is_public": bool(dash.is_public),
    }


@router.post("/{dashboard_id}/clone-template")
def clone_from_template(dashboard_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "dashboard", "*", "add")
    src = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    if not src.is_template and not src.is_public:
        enforce_permission(db, user, "dashboard", src.id, "view")
    nd = Dashboard(
        workspace_id=src.workspace_id, title=f"{src.title} (Workspace Copy)",
        description=src.description, theme_id=src.theme_id, is_template=False, created_by=user.id,
    )
    db.add(nd)
    db.flush()
    page_map = {}
    for p in db.query(DashboardPage).filter(DashboardPage.dashboard_id == src.id).all():
        np = DashboardPage(dashboard_id=nd.id, title=p.title, page_order=p.page_order, is_drill_through=p.is_drill_through)
        db.add(np)
        db.flush()
        page_map[p.id] = np.id
        db.add(DashboardLayout(page_id=np.id, columns_count=12, layout_json=[]))
    for w in db.query(Widget).filter(Widget.dashboard_id == src.id).all():
        nw = Widget(
            dashboard_id=nd.id, page_id=page_map[w.page_id], title=w.title, description=w.description,
            chart_type=w.chart_type, dataset_id=w.dataset_id, layout_x=w.layout_x, layout_y=w.layout_y,
            layout_w=w.layout_w, layout_h=w.layout_h,
        )
        db.add(nw)
        db.flush()
        cfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
        wq = db.query(WidgetQuery).filter(WidgetQuery.widget_id == w.id).first()
        if cfg:
            db.add(WidgetConfig(widget_id=nw.id, style_json=cfg.style_json, visualization_json=cfg.visualization_json, interactions_json=cfg.interactions_json, advanced_json=cfg.advanced_json))
        if wq:
            db.add(WidgetQuery(widget_id=nw.id, dataset_id=wq.dataset_id, query_mode=wq.query_mode, sql_text=wq.sql_text, visual_spec_json=wq.visual_spec_json))
    db.commit()
    return {"id": nd.id, "title": nd.title}


class NamedLayoutCreateBody(BaseModel):
    name: str
    is_default: bool = False
    layout_json: Optional[dict[str, Any]] = None


@router.get("/{dashboard_id}/named-layouts")
def list_named_layouts(
    dashboard_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "view")
    rows = (
        db.query(NamedDashboardLayout)
        .filter(NamedDashboardLayout.dashboard_id == dash.id)
        .order_by(NamedDashboardLayout.is_default.desc(), NamedDashboardLayout.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "is_default": r.is_default,
            "layout_json": r.layout_json,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/{dashboard_id}/named-layouts")
def save_named_layout(
    dashboard_id: str,
    body: NamedLayoutCreateBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=get_client_ip(request))
    clean_name = body.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Layout name is required")

    layout_payload = body.layout_json
    if not layout_payload:
        pages_snap: dict[str, Any] = {}
        pages = db.query(DashboardPage).filter(DashboardPage.dashboard_id == dash.id).all()
        widgets = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
        for p in pages:
            dl = db.query(DashboardLayout).filter(DashboardLayout.page_id == p.id).first()
            p_widgets = [w for w in widgets if w.page_id == p.id]
            pages_snap[p.id] = {
                "columns_count": dl.columns_count if dl else 12,
                "items": [
                    {"i": w.id, "x": w.layout_x, "y": w.layout_y, "w": w.layout_w, "h": w.layout_h}
                    for w in p_widgets
                ],
            }
        layout_payload = {"pages": pages_snap}

    if body.is_default:
        db.query(NamedDashboardLayout).filter(NamedDashboardLayout.dashboard_id == dash.id).update(
            {"is_default": False}
        )

    existing = (
        db.query(NamedDashboardLayout)
        .filter(NamedDashboardLayout.dashboard_id == dash.id, NamedDashboardLayout.name == clean_name)
        .first()
    )
    if existing:
        existing.layout_json = layout_payload
        existing.is_default = body.is_default
        row = existing
    else:
        row = NamedDashboardLayout(
            dashboard_id=dash.id,
            name=clean_name,
            is_default=body.is_default,
            layout_json=layout_payload,
            created_by=user.id,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "name": row.name,
        "is_default": row.is_default,
        "layout_json": row.layout_json,
    }


@router.post("/{dashboard_id}/named-layouts/{layout_id}/apply")
def apply_named_layout(
    dashboard_id: str,
    layout_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=get_client_ip(request))
    row = (
        db.query(NamedDashboardLayout)
        .filter(NamedDashboardLayout.id == layout_id, NamedDashboardLayout.dashboard_id == dash.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Named layout not found")

    pages_snap = (row.layout_json or {}).get("pages") or {}
    widgets_by_id = {w.id: w for w in db.query(Widget).filter(Widget.dashboard_id == dash.id).all()}
    for page_id, pdata in pages_snap.items():
        dl = db.query(DashboardLayout).filter(DashboardLayout.page_id == page_id).first()
        items = pdata.get("items") or []
        if dl:
            dl.columns_count = int(pdata.get("columns_count") or dl.columns_count)
            dl.layout_json = items
        for it in items:
            w = widgets_by_id.get(str(it.get("i") or ""))
            if w and w.page_id == page_id:
                w.layout_x = int(it.get("x") or 0)
                w.layout_y = int(it.get("y") or 0)
                w.layout_w = max(2, int(it.get("w") or 6))
                w.layout_h = max(2, int(it.get("h") or 5))
    db.commit()
    return {"status": "applied", "layout_id": row.id, "name": row.name}


@router.delete("/{dashboard_id}/named-layouts/{layout_id}")
def delete_named_layout(
    dashboard_id: str,
    layout_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "edit", ip_address=get_client_ip(request))
    row = (
        db.query(NamedDashboardLayout)
        .filter(NamedDashboardLayout.id == layout_id, NamedDashboardLayout.dashboard_id == dash.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Named layout not found")
    db.delete(row)
    db.commit()
    return {"status": "deleted"}
