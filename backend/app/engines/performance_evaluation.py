"""DuckDB SQL-first Analytics, Materialized Summary Cache, RBAC/Scope Enforcement,
Data Quality, Multi-Basis Time Filtering, Overdue Bucketing & Traceability Engine
for the Performance Evaluation Module.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.core.rls_cls import (
    DataSecurityContext,
    apply_cls_and_masking,
    build_data_security_context,
    build_security_projection_and_where,
)
from app.core.validation import gregorian_to_jalali, jalali_to_gregorian, parse_flexible_date
from app.engines.perf_eval_helpers import (
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
    METRIC_CATALOG,
    build_jalali_lookup_rows,
    compute_composite_score,
    compute_gini_and_imbalance,
    compute_working_hours_between,
    evaluate_comparability,
    generate_smart_executive_signals,
)
from app.engines.process_contract import (
    COMPAT_FINISHED_SUBSTRINGS,
    COMPAT_IN_PROGRESS_SUBSTRINGS,
    norm_py_text,
    sql_norm_col,
    sql_numeric_expr,
    sql_status_bucket_expr,
    sql_timestamp_expr,
    suggest_canonical_mapping,
)
from app.engines.warehouse import warehouse
from app.models.data import Dataset
from app.models.identity import User
from app.models.intelligence import ProcessDatasetMapping
from app.models.performance_eval import (
    PerfEvalAlertRule,
    PerfEvalAlertState,
    PerfEvalConfigVersion,
    PerfEvalOrgAssignment,
    PerfEvalScopeBinding,
)

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
VALID_TIME_BASES = ("entered_at", "exited_at", "event_time", "case_closed_at")

_SUMMARY_LOCKS: dict[str, bool] = {}


# ---------------------------------------------------------------------------
# 1. Server-Authoritative Scope & RBAC Resolver
# ---------------------------------------------------------------------------
@dataclass
class PerfEvalUserScope:
    user_id: str
    username: str
    organization_id: str
    role_level: str  # system_admin | deputy_manager | office_manager | regular_user | report_viewer
    allowed_deputies: list[str]
    allowed_offices: list[str]
    allowed_assignees: list[str]
    mask_individual_names: bool
    can_view_self: bool
    can_view_office: bool
    can_view_deputy: bool
    can_view_org: bool
    can_compare: bool
    can_view_bottlenecks: bool
    can_view_executive: bool
    can_view_raw: bool
    can_export: bool
    can_manage_settings: bool
    can_submit_appeal: bool
    can_review_appeal: bool

    def scope_cache_key(self) -> str:
        payload = {
            "role_level": self.role_level,
            "deps": sorted(self.allowed_deputies),
            "offs": sorted(self.allowed_offices),
            "assgs": sorted(self.allowed_assignees),
            "mask": self.mask_individual_names,
            "raw": self.can_view_raw,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def resolve_user_perf_scope(db: Session, user: User) -> PerfEvalUserScope:
    eff = permission_resolver.get_effective_permissions_summary(db, user)
    roles = set(eff.get("roles") or [])
    is_super = bool(eff.get("is_super_admin"))

    def _has(act: str) -> bool:
        return permission_resolver.resolve(db, user, "perf_eval", "*", act).allowed

    binding = (
        db.query(PerfEvalScopeBinding)
        .filter(PerfEvalScopeBinding.organization_id == user.organization_id, PerfEvalScopeBinding.user_id == user.id)
        .first()
    )

    # Determine role hierarchy strictly from binding or authoritative roles
    if is_super or "org_admin" in roles or "dashboard_admin" in roles or _has("manage_settings"):
        role_level = "system_admin"
    elif binding and binding.role_level in ("system_admin", "deputy_manager", "office_manager", "regular_user", "report_viewer"):
        role_level = binding.role_level
    elif "deputy_manager" in roles:
        role_level = "deputy_manager"
    elif "office_manager" in roles:
        role_level = "office_manager"
    elif ("report_viewer" in roles or "executive_viewer" in roles or "data_analyst" in roles) and _has("view_org"):
        role_level = "report_viewer"
    else:
        role_level = "regular_user"

    profile_full_name = norm_py_text(user.profile.full_name) if user.profile and user.profile.full_name else ""
    profile_dept = norm_py_text(user.profile.department) if user.profile and user.profile.department else ""
    profile_org_unit = norm_py_text(user.profile.org_unit) if user.profile and user.profile.org_unit else ""

    allowed_deputies: list[str] = []
    allowed_offices: list[str] = []
    allowed_assignees: list[str] = []
    mask_names = bool(binding.mask_individual_names) if binding else False

    if binding:
        allowed_deputies = [norm_py_text(x) for x in (binding.allowed_deputies_json or []) if norm_py_text(x)]
        allowed_offices = [norm_py_text(x) for x in (binding.allowed_offices_json or []) if norm_py_text(x)]
        allowed_assignees = [norm_py_text(x) for x in (binding.assignee_aliases_json or []) if norm_py_text(x)]

    if role_level == "deputy_manager" and not allowed_deputies:
        if profile_dept:
            allowed_deputies = [profile_dept]
        elif profile_org_unit:
            allowed_deputies = [profile_org_unit]
    if role_level == "office_manager" and not allowed_offices:
        if profile_org_unit:
            allowed_offices = [profile_org_unit]
        elif profile_dept:
            allowed_offices = [profile_dept]
    if role_level == "regular_user" and not allowed_assignees:
        cands = [x for x in (profile_full_name, norm_py_text(user.username)) if x]
        allowed_assignees = list(dict.fromkeys(cands))

    # Effective capability flags constrained by role_level (prevent privilege leakage)
    has_any_perf_perm = any(
        _has(act)
        for act in (
            "view_self", "view_office", "view_deputy", "view_org",
            "compare", "view_bottlenecks", "view_executive",
            "manage_settings", "submit_appeal", "review_appeal",
        )
    )
    can_view_self = is_super or _has("view_self") or (
        has_any_perf_perm and role_level in ("system_admin", "deputy_manager", "office_manager", "regular_user")
    )
    can_view_office = is_super or (_has("view_office") and role_level in ("system_admin", "deputy_manager", "office_manager", "report_viewer"))
    can_view_deputy = is_super or (_has("view_deputy") and role_level in ("system_admin", "deputy_manager", "report_viewer"))
    can_view_org = is_super or (_has("view_org") and role_level in ("system_admin", "report_viewer"))

    return PerfEvalUserScope(
        user_id=user.id,
        username=user.username,
        organization_id=user.organization_id,
        role_level=role_level,
        allowed_deputies=allowed_deputies,
        allowed_offices=allowed_offices,
        allowed_assignees=allowed_assignees,
        mask_individual_names=mask_names,
        can_view_self=can_view_self,
        can_view_office=can_view_office,
        can_view_deputy=can_view_deputy,
        can_view_org=can_view_org,
        can_compare=is_super or _has("compare"),
        can_view_bottlenecks=is_super or _has("view_bottlenecks"),
        can_view_executive=is_super or _has("view_executive"),
        can_view_raw=is_super or (_has("view_raw") and role_level != "report_viewer") or (_has("view_raw") and role_level == "report_viewer"),
        can_export=is_super or _has("export"),
        can_manage_settings=is_super or _has("manage_settings"),
        can_submit_appeal=is_super or _has("submit_appeal"),
        can_review_appeal=is_super or (_has("review_appeal") and role_level in ("system_admin", "deputy_manager", "office_manager")),
    )


def _apply_scope_where(scope: PerfEvalUserScope, filters: dict[str, Any], enforce_requested: bool = True) -> tuple[list[str], list[Any]]:
    """Builds mandatory server-side WHERE clauses + rejects cross-scope IDOR attempts."""
    clauses: list[str] = []
    params: list[Any] = []

    req_deputies = [norm_py_text(x) for x in (filters.get("deputies") or []) if norm_py_text(x)]
    req_offices = [norm_py_text(x) for x in (filters.get("offices") or []) if norm_py_text(x)]
    req_persons = [norm_py_text(x) for x in (filters.get("assignees") or []) if norm_py_text(x)]
    if filters.get("person"):
        p_norm = norm_py_text(str(filters.get("person")))
        if p_norm and p_norm not in req_persons:
            req_persons.append(p_norm)
    if filters.get("office"):
        o_norm = norm_py_text(str(filters.get("office")))
        if o_norm and o_norm not in req_offices:
            req_offices.append(o_norm)
    if filters.get("deputy"):
        d_norm = norm_py_text(str(filters.get("deputy")))
        if d_norm and d_norm not in req_deputies:
            req_deputies.append(d_norm)

    if scope.role_level == "regular_user":
        if enforce_requested:
            if req_persons and not set(req_persons).issubset(set(scope.allowed_assignees)):
                raise PermissionError("دسترسی غیرمجاز: شما فقط مجاز به مشاهده عملکرد فردی خودتان هستید.")
            if req_offices or req_deputies:
                raise PermissionError("دسترسی غیرمجاز: فیلتر دفتر یا معاونت برای کاربر عادی مجاز نیست.")
        if not scope.allowed_assignees:
            clauses.append("1 = 0")  # fail-closed
        else:
            ph = ", ".join("?" for _ in scope.allowed_assignees)
            clauses.append(f"assg_norm IN ({ph})")
            params.extend(scope.allowed_assignees)

    elif scope.role_level == "office_manager":
        if enforce_requested:
            if req_deputies:
                raise PermissionError("دسترسی غیرمجاز: مدیر دفتر مجاز به دسترسی در سطح معاونت نیست.")
            if req_offices and not set(req_offices).issubset(set(scope.allowed_offices)):
                raise PermissionError("دسترسی غیرمجاز: دفتر انتخاب‌شده خارج از محدوده مسئولیت شماست.")
        if not scope.allowed_offices:
            clauses.append("1 = 0")
        else:
            ph = ", ".join("?" for _ in scope.allowed_offices)
            clauses.append(f"off_resolved IN ({ph})")
            params.extend(scope.allowed_offices)

    elif scope.role_level == "deputy_manager":
        if enforce_requested:
            if req_deputies and not set(req_deputies).issubset(set(scope.allowed_deputies)):
                raise PermissionError("دسترسی غیرمجاز: معاونت انتخاب‌شده خارج از محدوده مسئولیت شماست.")
        if not scope.allowed_deputies:
            clauses.append("1 = 0")
        else:
            ph = ", ".join("?" for _ in scope.allowed_deputies)
            clauses.append(f"dep_resolved IN ({ph})")
            params.extend(scope.allowed_deputies)

    return clauses, params


# ---------------------------------------------------------------------------
# 2. Config, Dataset Discovery & Materialized Summary Builder
# ---------------------------------------------------------------------------
def resolve_perf_dataset(db: Session, org_id: str, dataset_id: Optional[str] = None) -> Dataset:
    if dataset_id:
        ds = db.query(Dataset).filter(Dataset.id == dataset_id, Dataset.organization_id == org_id).first()
        if not ds:
            raise ValueError("دیتاست انتخاب‌شده یافت نشد.")
        return ds

    # Prefer explicit perf_eval dataset, then wh_process_bpmn_events, then any mapped dataset
    ds = (
        db.query(Dataset)
        .filter(Dataset.organization_id == org_id, Dataset.warehouse_table == "wh_perf_eval_events")
        .first()
    )
    if ds:
        return ds
    ds = (
        db.query(Dataset)
        .filter(Dataset.organization_id == org_id, Dataset.warehouse_table == "wh_process_bpmn_events")
        .first()
    )
    if ds:
        return ds
    mapping = db.query(ProcessDatasetMapping).filter(ProcessDatasetMapping.organization_id == org_id).first()
    if mapping:
        ds = db.query(Dataset).filter(Dataset.id == mapping.dataset_id, Dataset.organization_id == org_id).first()
        if ds:
            return ds
    raise ValueError("هیچ دیتاست رویداد کارتابل در سازمان یافت نشد.")


def get_active_perf_config(db: Session, org_id: str, dataset_id: Optional[str] = None) -> dict[str, Any]:
    cfg = None
    if dataset_id:
        cfg = (
            db.query(PerfEvalConfigVersion)
            .filter(
                PerfEvalConfigVersion.organization_id == org_id,
                PerfEvalConfigVersion.dataset_id == dataset_id,
                PerfEvalConfigVersion.is_active == True,
            )
            .order_by(PerfEvalConfigVersion.version_number.desc())
            .first()
        )
    if not cfg:
        cfg = (
            db.query(PerfEvalConfigVersion)
            .filter(
                PerfEvalConfigVersion.organization_id == org_id,
                PerfEvalConfigVersion.dataset_id == None,  # noqa: E711
                PerfEvalConfigVersion.is_active == True,
            )
            .order_by(PerfEvalConfigVersion.version_number.desc())
            .first()
        )
    if not cfg:
        return {
            "id": None,
            "version_number": 1,
            "field_mapping": {},
            "weights": dict(DEFAULT_WEIGHTS),
            "thresholds": dict(DEFAULT_THRESHOLDS),
            "working_calendar": {
                "enabled": True,
                "timezone": "Asia/Tehran",
                "work_weekdays": [5, 6, 0, 1, 2],
                "start_hour": 8,
                "end_hour": 16,
                "holidays_jalali": [],
            },
            "office_to_deputy_map": {},
            "status_mapping": {},
            "completion_rule": {"confirmed": False, "terminal_steps": []},
        }
    return {
        "id": cfg.id,
        "version_number": cfg.version_number,
        "changelog": cfg.changelog,
        "field_mapping": cfg.field_mapping_json or {},
        "weights": {**DEFAULT_WEIGHTS, **(cfg.weights_json or {})},
        "thresholds": {**DEFAULT_THRESHOLDS, **(cfg.thresholds_json or {})},
        "working_calendar": cfg.working_calendar_json or {
            "enabled": True,
            "timezone": "Asia/Tehran",
            "work_weekdays": [5, 6, 0, 1, 2],
            "start_hour": 8,
            "end_hour": 16,
            "holidays_jalali": [],
        },
        "office_to_deputy_map": cfg.office_to_deputy_map_json or {},
        "status_mapping": cfg.status_mapping_json or {},
        "completion_rule": cfg.completion_rule_json or {"confirmed": False, "terminal_steps": []},
    }


def resolve_perf_field_mapping(
    db: Session,
    dataset: Dataset,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    cols_meta = warehouse.describe_table(dataset.warehouse_table)
    col_names = [c["column_name"] for c in cols_meta]
    col_types = {c["column_name"]: c["column_type"] for c in cols_meta}

    # Base auto detection from unified process_contract
    auto = suggest_canonical_mapping(cols_meta)
    resolved: dict[str, Any] = {
        k: v for k, v in (auto.get("mapping") or {}).items() if isinstance(v, str) and v in col_names
    }

    # Optional activity_type detection
    if "activity_type_field" not in resolved:
        for cn in col_names:
            low = cn.lower()
            if low in ("activity_type", "نوع_فعالیت", "نوع فعالیت", "action_type", "task_type"):
                resolved["activity_type_field"] = cn
                break
        if "activity_type_field" not in resolved:
            for cn in col_names:
                if "نوع فعالیت" in norm_py_text(cn):
                    resolved["activity_type_field"] = cn
                    break

    # Apply confirmed ProcessDatasetMapping if any
    pm = (
        db.query(ProcessDatasetMapping)
        .filter(ProcessDatasetMapping.dataset_id == dataset.id, ProcessDatasetMapping.organization_id == dataset.organization_id)
        .first()
    )
    if pm and isinstance(pm.mapping_json, dict):
        for k, v in pm.mapping_json.items():
            if v and v in col_names:
                resolved[k] = v

    # Apply PerfEvalConfigVersion overrides (highest priority)
    for k, v in (cfg.get("field_mapping") or {}).items():
        if v is None or v == "":
            resolved.pop(k, None)
        elif isinstance(v, str) and v in col_names:
            resolved[k] = v

    return {
        "mapping": resolved,
        "available_columns": cols_meta,
        "column_types": col_types,
        "candidates": auto.get("candidates") or {},
        "warnings": auto.get("warnings") or [],
    }


def _ensure_perf_summary_table(
    db: Session,
    user: User,
    dataset: Dataset,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Builds or reuses a security-scoped, version-pinned materialized summary table in DuckDB."""
    if not IDENT_RE.match(dataset.warehouse_table) or not warehouse.table_exists(dataset.warehouse_table):
        raise ValueError("جدول انبار داده برای این دیتاست موجود نیست.")

    sec_ctx: DataSecurityContext = build_data_security_context(db, user, dataset.id)
    mapping_info = resolve_perf_field_mapping(db, dataset, cfg)
    mp = mapping_info["mapping"]
    col_types = mapping_info["column_types"]
    cols_meta = mapping_info["available_columns"]

    # Include assignment table state & config version in summary fingerprint
    assign_rows = (
        db.query(PerfEvalOrgAssignment)
        .filter(PerfEvalOrgAssignment.organization_id == user.organization_id)
        .order_by(PerfEvalOrgAssignment.assignee_name, PerfEvalOrgAssignment.valid_from)
        .all()
    )
    assign_sig = "|".join(
        f"{a.assignee_name}:{a.office_name}:{a.deputy_name}:{a.valid_from.isoformat()}:{a.valid_to.isoformat() if a.valid_to else ''}"
        for a in assign_rows
    )

    tz_name = str((cfg.get("working_calendar") or {}).get("timezone") or "Asia/Tehran")
    if tz_name not in ("Asia/Tehran", "UTC"):
        tz_name = "Asia/Tehran"

    fingerprint_src = json.dumps(
        {
            "ds_id": dataset.id,
            "ds_rows": dataset.row_count,
            "ds_ref": dataset.last_refreshed_at.isoformat() if dataset.last_refreshed_at else "",
            "sec_hash": sec_ctx.context_hash,
            "cfg_id": cfg.get("id"),
            "cfg_ver": cfg.get("version_number"),
            "mp": mp,
            "o2d": cfg.get("office_to_deputy_map") or {},
            "st_map": cfg.get("status_mapping") or {},
            "term_steps": (cfg.get("completion_rule") or {}).get("terminal_steps") or [],
            "tz": tz_name,
            "assign": assign_sig,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    mv_hash = hashlib.sha256(fingerprint_src.encode()).hexdigest()[:14]
    mv_table = f"perf_mv_{mv_hash}"

    proc_col = mp.get("process_field")
    step_col = mp.get("step_field")
    req_col = mp.get("request_id_field")
    row_id_col = mp.get("row_id_field")
    ent_col = mp.get("entered_at_field")
    ext_col = mp.get("exited_at_field")
    wait_col = mp.get("wait_field")
    std_col = mp.get("standard_time_field")
    stat_col = mp.get("status_field")
    assg_col = mp.get("assignee_field")
    post_col = mp.get("org_post_field")
    off_col = mp.get("office_field")
    dep_col = mp.get("deputy_field")
    act_type_col = mp.get("activity_type_field")

    # Determine attribution state honestly
    has_event_office = bool(off_col)
    has_event_deputy = bool(dep_col)
    has_o2d_map = bool(cfg.get("office_to_deputy_map"))
    has_org_history = len(assign_rows) > 0
    historical_attribution_limited = not (has_event_office and (has_event_deputy or has_o2d_map or has_org_history))
    if not has_org_history and has_event_office and has_event_deputy:
        # Event log contains snapshot columns at event time, yet HR history table is absent
        historical_attribution_note = (
            "دفتر و معاونت از ستون‌های ثبت‌شده در لحظه رخداد رویداد خوانده شده‌اند؛ "
            "جدول مستقل تاریخچه انتقال پرسنل (org_history) در سامانه ثبت نشده است."
        )
    elif has_org_history:
        historical_attribution_note = "انتساب سازمانی با تطبیق تاریخچه زمانی انتساب‌ها تکمیل شده است."
    elif has_o2d_map and not has_event_deputy:
        historical_attribution_note = "ستون معاونت در دیتاست موجود نیست؛ معاونت بر اساس جدول نگاشت «دفتر به معاونت» در تنظیمات استخراج شده است."
        historical_attribution_limited = True
    else:
        historical_attribution_note = "محدودیت انتساب تاریخی: ستون معاونت یا سابقه جابه‌جایی زمانی پرسنل در داده موجود نیست."
        historical_attribution_limited = True

    meta = {
        "mv_table": mv_table,
        "mv_hash": mv_hash,
        "mapping": mp,
        "sec_ctx": sec_ctx,
        "tz_name": tz_name,
        "has_process": bool(proc_col),
        "has_step": bool(step_col),
        "has_object_id": bool(req_col),
        "has_row_id": bool(row_id_col),
        "has_entered_at": bool(ent_col),
        "has_exited_at": bool(ext_col),
        "has_wait": bool(wait_col),
        "has_sla": bool(std_col),
        "has_status": bool(stat_col),
        "has_assignee": bool(assg_col),
        "has_post": bool(post_col),
        "has_office": has_event_office,
        "has_deputy": has_event_deputy or has_o2d_map or has_org_history,
        "has_raw_deputy_col": has_event_deputy,
        "has_activity_type": bool(act_type_col),
        "historical_attribution_limited": historical_attribution_limited,
        "historical_attribution_note": historical_attribution_note,
    }

    if warehouse.table_exists(mv_table):
        return meta

    # Build isolated base security projection (RLS/CLS/Masking enforced BEFORE summary materialization)
    sub_sql, sub_params, visible_cols = build_security_projection_and_where(
        dataset.warehouse_table, cols_meta, sec_ctx
    )
    vis_set = set(visible_cols)

    def _safe_col(c: Optional[str]) -> Optional[str]:
        return c if (c and c in vis_set) else None

    proc_col = _safe_col(proc_col)
    step_col = _safe_col(step_col)
    req_col = _safe_col(req_col)
    row_id_col = _safe_col(row_id_col)
    ent_col = _safe_col(ent_col)
    ext_col = _safe_col(ext_col)
    wait_col = _safe_col(wait_col)
    std_col = _safe_col(std_col)
    stat_col = _safe_col(stat_col)
    assg_col = _safe_col(assg_col)
    post_col = _safe_col(post_col)
    off_col = _safe_col(off_col)
    dep_col = _safe_col(dep_col)
    act_type_col = _safe_col(act_type_col)

    proc_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(proc_col)}), ''), 'فرایند عمومی')" if proc_col else "'فرایند عمومی'"
    step_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(step_col)}), ''), 'گام نامشخص')" if step_col else "'گام نامشخص'"
    req_expr = f"NULLIF(TRIM({sql_norm_col(req_col)}), '')" if req_col else "NULL"
    row_id_expr = f"TRY_CAST(\"{row_id_col}\" AS BIGINT)" if row_id_col else "ROW_NUMBER() OVER ()"
    row_id_str_expr = (
        f"NULLIF(TRIM(CAST(\"{row_id_col}\" AS VARCHAR)), '')"
        if row_id_col
        else "CAST(ROW_NUMBER() OVER () AS VARCHAR)"
    )
    ent_expr = sql_timestamp_expr(ent_col, col_types.get(ent_col), check_jalali=True) if ent_col else "CAST(NULL AS TIMESTAMPTZ)"
    ext_expr = sql_timestamp_expr(ext_col, col_types.get(ext_col), check_jalali=True) if ext_col else "CAST(NULL AS TIMESTAMPTZ)"
    wait_expr = sql_numeric_expr(wait_col, col_types.get(wait_col)) if wait_col else "CAST(NULL AS DOUBLE)"
    std_expr = sql_numeric_expr(std_col, col_types.get(std_col)) if std_col else "CAST(NULL AS DOUBLE)"

    st_map = cfg.get("status_mapping") or {}
    custom_fin = [k for k, v in st_map.items() if v == "finished"]
    custom_prog = [k for k, v in st_map.items() if v == "in_progress"]
    stat_expr = sql_status_bucket_expr(stat_col, custom_finished=custom_fin, custom_in_progress=custom_prog) if stat_col else "'in_progress'"

    assg_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(assg_col)}), ''), 'تخصیص‌نیافته')" if assg_col else "'تخصیص‌نیافته'"
    post_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(post_col)}), ''), 'سمت نامشخص')" if post_col else "'سمت نامشخص'"
    off_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(off_col)}), ''), 'دفتر نامشخص')" if off_col else "'دفتر نامشخص'"
    dep_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(dep_col)}), ''), 'معاونت نامشخص')" if dep_col else "'معاونت نامشخص'"
    act_expr = f"COALESCE(NULLIF(TRIM({sql_norm_col(act_type_col)}), ''), 'ثبت‌نشده')" if act_type_col else "'ثبت‌نشده'"

    # Build SQL office -> deputy CASE mapping if configured
    o2d_map = {norm_py_text(k): norm_py_text(v) for k, v in (cfg.get("office_to_deputy_map") or {}).items() if norm_py_text(k) and norm_py_text(v)}
    if o2d_map:
        o2d_cases = " ".join(
            f"WHEN '{k.replace(chr(39), chr(39)*2)}' THEN '{v.replace(chr(39), chr(39)*2)}'"
            for k, v in o2d_map.items()
        )
        dep_with_map_expr = f"CASE WHEN dep_raw != 'معاونت نامشخص' THEN dep_raw ELSE COALESCE(CASE off_raw {o2d_cases} ELSE NULL END, 'معاونت نامشخص') END"
    else:
        dep_with_map_expr = "dep_raw"

    # Build optional assignment history VALUES CTE
    assign_cte = ""
    assign_join = ""
    off_final_expr = "off_raw"
    dep_final_expr = dep_with_map_expr
    post_final_expr = "post_raw"
    attr_src_expr = "'event_col'" if (off_col and dep_col) else ("'office_to_deputy_map'" if o2d_map else "'unattributed'")

    if assign_rows:
        tuples_sql = []
        for a in assign_rows[:500]:
            an = norm_py_text(a.assignee_name).replace("'", "''")
            op_v = norm_py_text(a.org_post or "").replace("'", "''")
            of_v = norm_py_text(a.office_name).replace("'", "''")
            dp_v = norm_py_text(a.deputy_name or "").replace("'", "''")
            vf = a.valid_from.astimezone(timezone.utc).isoformat()
            vt = f"TIMESTAMPTZ '{a.valid_to.astimezone(timezone.utc).isoformat()}'" if a.valid_to else "CAST(NULL AS TIMESTAMPTZ)"
            tuples_sql.append(f"('{an}', '{op_v}', '{of_v}', '{dp_v}', TIMESTAMPTZ '{vf}', {vt})")
        assign_cte = (
            ", _assign_hist AS ("
            "SELECT * FROM (VALUES " + ", ".join(tuples_sql) + ") AS _t(a_name, a_post, a_off, a_dep, v_from, v_to)"
            ")"
        )
        assign_join = (
            "LEFT JOIN _assign_hist ah ON ah.a_name = b.assg_norm "
            "AND b.evt_ts IS NOT NULL AND b.evt_ts >= ah.v_from "
            "AND (ah.v_to IS NULL OR b.evt_ts <= ah.v_to)"
        )
        off_final_expr = "COALESCE(NULLIF(ah.a_off, ''), b.off_raw)"
        dep_final_expr = f"COALESCE(NULLIF(ah.a_dep, ''), {dep_with_map_expr})"
        post_final_expr = "COALESCE(NULLIF(ah.a_post, ''), b.post_raw)"
        attr_src_expr = f"CASE WHEN ah.a_off IS NOT NULL THEN 'org_history' ELSE {attr_src_expr} END"

    # Terminal steps clause for case completion certainty
    comp_rule = cfg.get("completion_rule") or {}
    term_steps = [norm_py_text(s).replace("'", "''") for s in (comp_rule.get("terminal_steps") or []) if norm_py_text(s)]
    term_cond = ""
    if term_steps and comp_rule.get("strict_terminal_steps"):
        tlist = ", ".join(f"'{s}'" for s in term_steps)
        term_cond = f" AND last_valid_step IN ({tlist})"

    ord_sql_pe = (
        "row_id ASC NULLS LAST, row_id_str ASC NULLS LAST, COALESCE(ent_ts, evt_ts) ASC NULLS LAST, "
        "(CASE st_b WHEN 'in_progress' THEN 2 WHEN 'finished' THEN 1 ELSE 0 END) ASC, _seq_no ASC"
        if row_id_col
        else "COALESCE(ent_ts, evt_ts) ASC NULLS LAST, row_id ASC NULLS LAST, "
        "(CASE st_b WHEN 'in_progress' THEN 2 WHEN 'finished' THEN 1 ELSE 0 END) ASC, _seq_no ASC"
    )

    base_select_sql = f"""
    WITH _sec_src AS ({sub_sql}),
    _raw_norm AS (
        SELECT
            ROW_NUMBER() OVER () AS _seq_no,
            {row_id_expr} AS row_id,
            {row_id_str_expr} AS row_id_str,
            {proc_expr} AS process_k,
            {req_expr} AS obj_k,
            CASE
                WHEN {req_expr} IS NOT NULL THEN ({proc_expr} || '::' || {req_expr})
                ELSE ('__NOROWID__::' || CAST(ROW_NUMBER() OVER () AS VARCHAR))
            END AS process_case_key,
            {step_expr} AS step_k,
            {act_expr} AS act_type_norm,
            {assg_expr} AS assg_norm,
            {post_expr} AS post_raw,
            {off_expr} AS off_raw,
            {dep_expr} AS dep_raw,
            {ent_expr} AS ent_ts,
            {ext_expr} AS ext_ts,
            COALESCE({ext_expr}, {ent_expr}) AS evt_ts,
            {wait_expr} AS wait_raw,
            {std_expr} AS std_raw,
            {stat_expr} AS st_b
        FROM _sec_src
    ){assign_cte},
    _enriched AS (
        SELECT
            b._seq_no,
            b.row_id,
            b.row_id_str,
            b.process_k,
            b.obj_k,
            b.process_case_key,
            b.step_k,
            b.act_type_norm,
            b.assg_norm,
            {post_final_expr} AS post_norm,
            {off_final_expr} AS off_resolved,
            {dep_final_expr} AS dep_resolved,
            {attr_src_expr} AS attr_src,
            b.ent_ts,
            b.ext_ts,
            b.evt_ts,
            CASE WHEN b.wait_raw IS NOT NULL AND b.wait_raw >= 0 THEN b.wait_raw ELSE NULL END AS wait_v,
            b.wait_raw,
            CASE WHEN b.std_raw IS NOT NULL AND b.std_raw > 0 THEN b.std_raw ELSE NULL END AS std_v,
            b.std_raw,
            b.st_b,
            CASE WHEN b.ent_ts IS NOT NULL AND b.ext_ts IS NOT NULL AND b.ext_ts < b.ent_ts THEN 1 ELSE 0 END AS is_exit_before_enter,
            CASE WHEN COUNT(*) OVER (
                PARTITION BY b.process_k, COALESCE(b.obj_k, ''), b.step_k, b.assg_norm, COALESCE(CAST(b.ent_ts AS VARCHAR), ''), COALESCE(CAST(b.wait_raw AS VARCHAR), ''), b.st_b
            ) > 1 AND ROW_NUMBER() OVER (
                PARTITION BY b.process_k, COALESCE(b.obj_k, ''), b.step_k, b.assg_norm, COALESCE(CAST(b.ent_ts AS VARCHAR), ''), COALESCE(CAST(b.wait_raw AS VARCHAR), ''), b.st_b
                ORDER BY b._seq_no
            ) > 1 THEN 1 ELSE 0 END AS is_exact_dup
        FROM _raw_norm b
        {assign_join}
    ),
    _ordered AS (
        SELECT
            *,
            ROW_NUMBER() OVER (
                PARTITION BY process_case_key
                ORDER BY {ord_sql_pe}
            ) AS case_ev_ord,
            COUNT(*) OVER (PARTITION BY process_case_key, step_k) AS step_visit_cnt
        FROM _enriched
    ),
    _case_lv AS (
        SELECT
            *,
            MAX(CASE WHEN st_b IN ('finished', 'in_progress') THEN case_ev_ord ELSE 0 END) OVER (PARTITION BY process_case_key) AS max_valid_ord
        FROM _ordered
    ),
    _case_agg AS (
        SELECT
            process_case_key,
            COUNT(*) AS case_step_count,
            COUNT(*) FILTER (WHERE st_b IN ('finished', 'in_progress')) AS valid_cnt,
            ARG_MAX(st_b, case_ev_ord) AS last_raw_st,
            ARG_MAX(row_id, case_ev_ord) AS last_raw_id,
            ARG_MAX(row_id_str, case_ev_ord) AS last_raw_id_str,
            MAX(CASE WHEN case_ev_ord = max_valid_ord THEN st_b ELSE NULL END) AS last_valid_st,
            MAX(CASE WHEN case_ev_ord = max_valid_ord THEN row_id ELSE NULL END) AS last_valid_id,
            MAX(CASE WHEN case_ev_ord = max_valid_ord THEN row_id_str ELSE NULL END) AS last_valid_id_str,
            MAX(CASE WHEN case_ev_ord = max_valid_ord THEN ent_ts ELSE NULL END) AS last_valid_ent_ts,
            MAX(CASE WHEN case_ev_ord = max_valid_ord THEN step_k ELSE NULL END) AS last_valid_step,
            MAX(evt_ts) AS case_last_evt_ts,
            MAX(CASE WHEN step_visit_cnt > 1 THEN 1 ELSE 0 END) AS case_has_rework
        FROM _case_lv
        GROUP BY process_case_key
    ),
    _case_par AS (
        SELECT
            a.process_case_key,
            MAX(CASE WHEN o.st_b = 'in_progress' AND (
                (a.last_valid_id_str IS NOT NULL AND o.row_id IS NOT DISTINCT FROM a.last_valid_id AND o.row_id_str IS NOT DISTINCT FROM a.last_valid_id_str)
                OR (o.ext_ts IS NULL AND a.last_valid_ent_ts IS NOT NULL AND o.ent_ts IS NOT NULL AND o.ent_ts >= a.last_valid_ent_ts)
            ) THEN 1 ELSE 0 END) AS has_parallel_open
        FROM _case_agg a
        INNER JOIN _ordered o ON o.process_case_key = a.process_case_key
        GROUP BY a.process_case_key
    ),
    _case_rollup AS (
        SELECT
            a.process_case_key,
            a.case_step_count,
            CASE
                WHEN a.valid_cnt = 0 THEN 'unknown'
                WHEN (a.last_raw_st = 'unknown' AND (a.last_raw_id IS DISTINCT FROM a.last_valid_id OR a.last_raw_id_str IS DISTINCT FROM a.last_valid_id_str)) AND a.last_valid_st = 'in_progress' THEN 'in_progress'
                WHEN (a.last_raw_st = 'unknown' AND (a.last_raw_id IS DISTINCT FROM a.last_valid_id OR a.last_raw_id_str IS DISTINCT FROM a.last_valid_id_str)) THEN 'unknown'
                WHEN a.last_valid_st = 'in_progress' THEN 'in_progress'
                WHEN a.last_valid_st = 'finished' AND COALESCE(p.has_parallel_open, 0) = 1 THEN 'in_progress'
                WHEN a.last_valid_st = 'finished'{term_cond} THEN 'finished'
                ELSE 'unknown'
            END AS case_status,
            a.case_last_evt_ts,
            a.case_has_rework
        FROM _case_agg a
        LEFT JOIN _case_par p ON p.process_case_key = a.process_case_key
    )
    SELECT
        o._seq_no,
        o.row_id,
        o.process_k,
        o.obj_k,
        o.process_case_key,
        o.step_k,
        o.act_type_norm,
        o.assg_norm,
        o.post_norm,
        o.off_resolved,
        o.dep_resolved,
        o.attr_src,
        o.ent_ts,
        o.ext_ts,
        o.evt_ts,
        o.wait_v,
        o.wait_raw,
        o.std_v,
        o.std_raw,
        o.st_b,
        o.is_exit_before_enter,
        o.is_exact_dup,
        o.case_ev_ord,
        CASE WHEN o.step_visit_cnt > 1 AND ROW_NUMBER() OVER (PARTITION BY o.process_case_key, o.step_k ORDER BY o.case_ev_ord) > 1 THEN 1 ELSE 0 END AS is_rework_event,
        cr.case_status,
        CASE WHEN cr.case_status = 'finished' THEN cr.case_last_evt_ts ELSE NULL END AS case_closed_ts,
        cr.case_step_count,
        cr.case_has_rework,
        CAST((o.ent_ts AT TIME ZONE '{tz_name}') AS DATE) AS d_ent_local,
        CAST((o.ext_ts AT TIME ZONE '{tz_name}') AS DATE) AS d_ext_local,
        CAST((o.evt_ts AT TIME ZONE '{tz_name}') AS DATE) AS d_evt_local,
        CAST((CASE WHEN cr.case_status = 'finished' THEN cr.case_last_evt_ts ELSE NULL END AT TIME ZONE '{tz_name}') AS DATE) AS d_closed_local
    FROM _ordered o
    JOIN _case_rollup cr ON cr.process_case_key = o.process_case_key
    """

    # Materialize stage 1 (without Jalali lookup) and then attach exact Jalali Y/M lookup in DuckDB
    stg1 = f"stg1_{mv_table}"
    warehouse.execute_raw(f'DROP TABLE IF EXISTS "{stg1}"')
    warehouse.execute_raw(f'CREATE TABLE "{stg1}" AS {base_select_sql}', sub_params)

    # Extract distinct local dates (< a few thousand even for millions of rows) for exact leap-safe Jalali conversion
    dates_res = warehouse.execute_query(
        f"""
        SELECT DISTINCT d FROM (
            SELECT d_ent_local AS d FROM "{stg1}" WHERE d_ent_local IS NOT NULL
            UNION
            SELECT d_ext_local AS d FROM "{stg1}" WHERE d_ext_local IS NOT NULL
            UNION
            SELECT d_evt_local AS d FROM "{stg1}" WHERE d_evt_local IS NOT NULL
            UNION
            SELECT d_closed_local AS d FROM "{stg1}" WHERE d_closed_local IS NOT NULL
        ) t
        """,
        limit=50000,
    )
    greg_dates: list[date] = []
    for r in dates_res["rows"]:
        dv = r.get("d")
        if isinstance(dv, str) and len(dv) >= 10:
            try:
                greg_dates.append(date.fromisoformat(dv[:10]))
            except Exception:
                pass
    j_rows = build_jalali_lookup_rows(greg_dates)
    j_lookup_table = f"jlu_{mv_table}"
    if j_rows:
        vals_sql = ", ".join(f"(DATE '{g}', '{ym}', '{jd}')" for g, ym, jd in j_rows)
        warehouse.execute_raw(
            f'CREATE OR REPLACE TABLE "{j_lookup_table}" AS SELECT * FROM (VALUES {vals_sql}) AS _j(g_date, j_ym, j_date)'
        )
    else:
        warehouse.execute_raw(
            f'CREATE OR REPLACE TABLE "{j_lookup_table}" (g_date DATE, j_ym VARCHAR, j_date VARCHAR)'
        )

    final_sql = f"""
    SELECT
        s.*,
        je.j_ym AS j_ym_ent, je.j_date AS j_date_ent,
        jx.j_ym AS j_ym_ext, jx.j_date AS j_date_ext,
        jv.j_ym AS j_ym_evt, jv.j_date AS j_date_evt,
        jc.j_ym AS j_ym_closed, jc.j_date AS j_date_closed
    FROM "{stg1}" s
    LEFT JOIN "{j_lookup_table}" je ON s.d_ent_local = je.g_date
    LEFT JOIN "{j_lookup_table}" jx ON s.d_ext_local = jx.g_date
    LEFT JOIN "{j_lookup_table}" jv ON s.d_evt_local = jv.g_date
    LEFT JOIN "{j_lookup_table}" jc ON s.d_closed_local = jc.g_date
    """
    warehouse.create_materialized_summary(mv_table, final_sql)
    warehouse.execute_raw(f'DROP TABLE IF EXISTS "{stg1}"')
    warehouse.execute_raw(f'DROP TABLE IF EXISTS "{j_lookup_table}"')
    return meta


# ---------------------------------------------------------------------------
# 3. Unified Time-Basis & Cascading Filter Compiler
# ---------------------------------------------------------------------------
def _parse_date_bounds(
    date_from: Optional[str],
    date_to: Optional[str],
    tz_name: str,
) -> tuple[Optional[datetime], Optional[datetime]]:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    dt_from: Optional[datetime] = None
    dt_to: Optional[datetime] = None
    if date_from:
        parsed = parse_flexible_date(str(date_from))
        if parsed:
            dt_from = datetime(parsed.year, parsed.month, parsed.day, 0, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    if date_to:
        parsed = parse_flexible_date(str(date_to))
        if parsed:
            dt_to = datetime(parsed.year, parsed.month, parsed.day, 23, 59, 59, 999000, tzinfo=tz).astimezone(timezone.utc)
    return dt_from, dt_to


def _build_query_where(
    meta: dict[str, Any],
    scope: PerfEvalUserScope,
    filters: dict[str, Any],
    *,
    apply_time_filter: bool = True,
    override_date_from: Optional[str] = None,
    override_date_to: Optional[str] = None,
    enforce_requested_scope: bool = True,
) -> tuple[str, list[Any], dict[str, Any]]:
    """Compiles unified time-basis + cascading filters + server-side scope into parameterized SQL WHERE."""
    time_basis = str(filters.get("time_basis") or "entered_at")
    if time_basis not in VALID_TIME_BASES:
        time_basis = "entered_at"

    if time_basis == "exited_at" and not meta.get("has_exited_at"):
        raise ValueError("ستون «زمان خروج از کارتابل» در دیتاست فعلی موجود نیست؛ لطفاً مبنای زمانی دیگری انتخاب کنید.")

    ts_col_map = {
        "entered_at": "ent_ts",
        "exited_at": "ext_ts",
        "event_time": "evt_ts",
        "case_closed_at": "case_closed_ts",
    }
    ym_col_map = {
        "entered_at": "j_ym_ent",
        "exited_at": "j_ym_ext",
        "event_time": "j_ym_evt",
        "case_closed_at": "j_ym_closed",
    }
    ts_col = ts_col_map[time_basis]
    ym_col = ym_col_map[time_basis]

    clauses, params = _apply_scope_where(scope, filters, enforce_requested=enforce_requested_scope)

    # Cascading dimension filters
    dim_map = [
        ("deputies", "dep_resolved"),
        ("offices", "off_resolved"),
        ("assignees", "assg_norm"),
        ("org_posts", "post_norm"),
        ("processes", "process_k"),
        ("steps", "step_k"),
        ("activity_types", "act_type_norm"),
    ]
    for fkey, col in dim_map:
        vals = [norm_py_text(v) for v in (filters.get(fkey) or []) if norm_py_text(v)]
        if vals:
            ph = ", ".join("?" for _ in vals)
            clauses.append(f"{col} IN ({ph})")
            params.extend(vals)

    # Single-select entity overrides (e.g. from drill-down or entity selector)
    if filters.get("person"):
        clauses.append("assg_norm = ?")
        params.append(norm_py_text(str(filters["person"])))
    if filters.get("office"):
        clauses.append("off_resolved = ?")
        params.append(norm_py_text(str(filters["office"])))
    if filters.get("deputy"):
        clauses.append("dep_resolved = ?")
        params.append(norm_py_text(str(filters["deputy"])))

    # Status filter (all | finished | in_progress | unknown)
    st_filter = str(filters.get("status") or "all").strip().lower()
    if st_filter in ("finished", "خاتمه یافته"):
        clauses.append("case_status = 'finished'")
    elif st_filter in ("in_progress", "درگردش", "در گردش"):
        clauses.append("case_status = 'in_progress'")
    elif st_filter in ("unknown", "نامشخص"):
        clauses.append("case_status = 'unknown'")

    # Date range filter on unified time_basis
    df_str = override_date_from if override_date_from is not None else filters.get("date_from")
    dt_str = override_date_to if override_date_to is not None else filters.get("date_to")
    dt_from, dt_to = _parse_date_bounds(df_str, dt_str, meta["tz_name"])

    if apply_time_filter:
        if time_basis == "case_closed_at" and (dt_from or dt_to):
            clauses.append("case_status = 'finished'")
        if dt_from:
            clauses.append(f"{ts_col} >= ?")
            params.append(dt_from)
        if dt_to:
            clauses.append(f"{ts_col} <= ?")
            params.append(dt_to)

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    ctx = {
        "time_basis": time_basis,
        "ts_col": ts_col,
        "ym_col": ym_col,
        "dt_from": dt_from,
        "dt_to": dt_to,
    }
    return where_sql, params, ctx


def _previous_period_bounds(
    mv_table: str,
    meta: dict[str, Any],
    scope: PerfEvalUserScope,
    filters: dict[str, Any],
    cur_ctx: dict[str, Any],
) -> tuple[Optional[str], Optional[str]]:
    """Computes symmetric previous period bounds (either from explicit date_from/date_to or latest month split)."""
    dt_from = cur_ctx.get("dt_from")
    dt_to = cur_ctx.get("dt_to")
    if dt_from and dt_to and dt_to > dt_from:
        span = dt_to - dt_from + timedelta(seconds=1)
        prev_to = dt_from - timedelta(seconds=1)
        prev_from = prev_to - span + timedelta(seconds=1)
        return prev_from.date().isoformat(), prev_to.date().isoformat()

    # Fallback: compare latest Jalali month vs previous Jalali months if no explicit dates given
    where_sql, params, ctx = _build_query_where(meta, scope, filters, apply_time_filter=False, enforce_requested_scope=False)
    ym_col = ctx["ym_col"]
    res = warehouse.execute_query(
        f'SELECT MIN({ctx["ts_col"]}) AS min_t, MAX({ctx["ts_col"]}) AS max_t FROM "{mv_table}" {where_sql}',
        params,
        limit=1,
    )
    row = res["rows"][0] if res["rows"] else {}
    if not row.get("min_t") or not row.get("max_t"):
        return None, None
    try:
        t_min = datetime.fromisoformat(str(row["min_t"]).replace("Z", "+00:00"))
        t_max = datetime.fromisoformat(str(row["max_t"]).replace("Z", "+00:00"))
    except Exception:
        return None, None
    mid = t_min + (t_max - t_min) / 2
    if (t_max - t_min).days < 14:
        return None, None
    return t_min.date().isoformat(), mid.date().isoformat()


# ---------------------------------------------------------------------------
# 4. Data Quality & Limitations Report
# ---------------------------------------------------------------------------
def compute_perf_data_quality(
    mv_table: str,
    meta: dict[str, Any],
    where_sql: str,
    params: list[Any],
    ts_col: str,
) -> dict[str, Any]:
    q = f"""
    SELECT
        COUNT(*) AS total_rows,
        COUNT(*) FILTER (WHERE step_k = 'گام نامشخص') AS missing_step_count,
        COUNT(*) FILTER (WHERE ent_ts IS NULL) AS missing_entered_at_count,
        COUNT(*) FILTER (WHERE ext_ts IS NULL) AS missing_exited_at_count,
        COUNT(*) FILTER (WHERE {ts_col} IS NULL) AS missing_time_basis_count,
        COUNT(*) FILTER (WHERE assg_norm = 'تخصیص‌نیافته') AS missing_assignee_count,
        COUNT(*) FILTER (WHERE off_resolved = 'دفتر نامشخص') AS missing_office_count,
        COUNT(*) FILTER (WHERE dep_resolved = 'معاونت نامشخص') AS missing_deputy_count,
        COUNT(*) FILTER (WHERE std_raw IS NULL) AS missing_std_count,
        COUNT(*) FILTER (WHERE std_raw IS NOT NULL AND std_raw <= 0) AS invalid_std_non_positive_count,
        COUNT(*) FILTER (WHERE wait_raw IS NULL) AS missing_wait_count,
        COUNT(*) FILTER (WHERE wait_raw IS NOT NULL AND wait_raw < 0) AS negative_wait_count,
        COUNT(*) FILTER (WHERE is_exit_before_enter = 1) AS exited_before_entered_count,
        COUNT(*) FILTER (WHERE is_exact_dup = 1) AS exact_duplicate_rows_count,
        COUNT(*) FILTER (WHERE st_b = 'unknown') AS unknown_status_count,
        COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS valid_sla_eval_count
    FROM "{mv_table}" {where_sql}
    """
    r = warehouse.execute_query(q, params, limit=1)["rows"][0]
    total = int(r.get("total_rows") or 0)

    # Check cross-process object_id collisions & id/timestamp inversions on scope
    q_col = f"""
    WITH _oids AS (
        SELECT obj_k, COUNT(DISTINCT process_k) AS pcnt
        FROM "{mv_table}" {where_sql}
        GROUP BY obj_k
        HAVING obj_k IS NOT NULL AND COUNT(DISTINCT process_k) > 1
    ),
    _inv AS (
        SELECT process_case_key, row_id, ent_ts,
               LAG(row_id) OVER (PARTITION BY process_case_key ORDER BY ent_ts ASC, row_id ASC) AS prev_id
        FROM "{mv_table}" {where_sql}
    )
    SELECT
        (SELECT COUNT(*) FROM _oids) AS cross_process_object_id_collisions,
        (SELECT COUNT(*) FROM _inv WHERE prev_id IS NOT NULL AND row_id < prev_id) AS id_timestamp_inversions_count
    """
    r2 = warehouse.execute_query(q_col, params + params, limit=1)["rows"][0]

    valid_sla = int(r.get("valid_sla_eval_count") or 0)
    sla_cov = round((valid_sla / max(total, 1)) * 100.0, 1) if total > 0 else 0.0

    issues: list[str] = []
    if not meta.get("has_exited_at"):
        issues.append("ستون زمان خروج از کارتابل (exited_at) در دیتاست وجود ندارد.")
    if not meta.get("has_raw_deputy_col") and not meta.get("has_deputy"):
        issues.append("ستون معاونت در دیتاست موجود نیست.")
    if meta.get("historical_attribution_limited"):
        issues.append(meta["historical_attribution_note"])
    if int(r.get("invalid_std_non_positive_count") or 0) > 0:
        issues.append(f"{r['invalid_std_non_positive_count']} ردیف دارای زمان استاندارد صفر یا منفی بوده و از نرخ SLA کنار گذاشته شدند.")
    if int(r.get("exited_before_entered_count") or 0) > 0:
        issues.append(f"{r['exited_before_entered_count']} ردیف زمان خروج قبل از ورود دارند (خطای زمانی داده خام).")
    if int(r2.get("cross_process_object_id_collisions") or 0) > 0:
        issues.append(f"{r2['cross_process_object_id_collisions']} شناسه پرونده میان چند فرایند مشترک بوده و با کلید مرکب (فرایند + پرونده) تفکیک شدند.")
    if int(r2.get("id_timestamp_inversions_count") or 0) > 0:
        issues.append(f"{r2['id_timestamp_inversions_count']} وارونگی بین ترتیب id و زمان ورود شناسایی و با زمان واقعی مرتب شد.")

    return {
        "total_rows": total,
        "valid_sla_eval_count": valid_sla,
        "sla_coverage_pct": sla_cov,
        "missing_step_count": int(r.get("missing_step_count") or 0),
        "missing_entered_at_count": int(r.get("missing_entered_at_count") or 0),
        "missing_exited_at_count": int(r.get("missing_exited_at_count") or 0),
        "missing_time_basis_count": int(r.get("missing_time_basis_count") or 0),
        "missing_assignee_count": int(r.get("missing_assignee_count") or 0),
        "missing_office_count": int(r.get("missing_office_count") or 0),
        "missing_deputy_count": int(r.get("missing_deputy_count") or 0),
        "missing_std_count": int(r.get("missing_std_count") or 0),
        "invalid_std_non_positive_count": int(r.get("invalid_std_non_positive_count") or 0),
        "missing_wait_count": int(r.get("missing_wait_count") or 0),
        "negative_wait_count": int(r.get("negative_wait_count") or 0),
        "exited_before_entered_count": int(r.get("exited_before_entered_count") or 0),
        "exact_duplicate_rows_count": int(r.get("exact_duplicate_rows_count") or 0),
        "unknown_status_count": int(r.get("unknown_status_count") or 0),
        "cross_process_object_id_collisions": int(r2.get("cross_process_object_id_collisions") or 0),
        "id_timestamp_inversions_count": int(r2.get("id_timestamp_inversions_count") or 0),
        "has_exited_at": meta.get("has_exited_at", False),
        "has_deputy": meta.get("has_deputy", False),
        "has_activity_type": meta.get("has_activity_type", False),
        "historical_attribution_limited": meta.get("historical_attribution_limited", True),
        "historical_attribution_note": meta.get("historical_attribution_note", ""),
        "issues_fa": issues,
    }


def _r(val: Any, digits: int = 2) -> Optional[float]:
    if val is None:
        return None
    try:
        return round(float(val), digits)
    except Exception:
        return None


def _overdue_cond_sql(dwell_policy: str, snapshot_iso: str) -> tuple[str, str]:
    """Returns (dwell_hours_sql_expr, overdue_boolean_expr) for active in_progress rows."""
    dwell_calc = f"CASE WHEN ent_ts IS NOT NULL THEN GREATEST(0.0, EXTRACT(EPOCH FROM (TIMESTAMPTZ '{snapshot_iso}' - ent_ts)) / 3600.0) ELSE NULL END"
    if dwell_policy == "wait_only":
        eff = "wait_v"
    elif dwell_policy == "dwell_only":
        eff = dwell_calc
    else:
        eff = f"CASE WHEN wait_v IS NOT NULL AND ({dwell_calc}) IS NOT NULL THEN GREATEST(wait_v, {dwell_calc}) ELSE COALESCE(wait_v, {dwell_calc}) END"
    return eff, f"(st_b = 'in_progress' AND std_v IS NOT NULL AND ({eff}) IS NOT NULL AND ({eff}) > std_v)"


# ---------------------------------------------------------------------------
# 5. Cascading Filter Options Endpoint Engine
# ---------------------------------------------------------------------------
def list_perf_eval_datasets(db: Session, org_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns (available_perf_datasets, all_org_datasets)."""
    configured_ids = {
        row[0]
        for row in db.query(PerfEvalConfigVersion.dataset_id)
        .filter(
            PerfEvalConfigVersion.organization_id == org_id,
            PerfEvalConfigVersion.dataset_id.isnot(None),
        )
        .all()
        if row[0]
    }
    mapped_ids = {
        row[0]
        for row in db.query(ProcessDatasetMapping.dataset_id)
        .filter(ProcessDatasetMapping.organization_id == org_id)
        .all()
        if row[0]
    }

    all_rows = (
        db.query(Dataset)
        .filter(Dataset.organization_id == org_id)
        .order_by(Dataset.name)
        .all()
    )
    available: list[dict[str, Any]] = []
    all_org: list[dict[str, Any]] = []
    for d in all_rows:
        pj = d.profile_json or {}
        is_perf = (
            d.id in configured_ids
            or d.id in mapped_ids
            or bool(pj.get("perf_eval_enabled"))
            or d.warehouse_table in ("wh_perf_eval_events", "wh_process_bpmn_events")
            or "perf" in (d.name or "").lower()
            or "کارتابل" in (d.name or "")
            or "فرایند" in (d.name or "")
            or "فرآیند" in (d.name or "")
            or "عملکرد" in (d.name or "")
        )
        entry = {
            "id": d.id,
            "name": d.name,
            "warehouse_table": d.warehouse_table,
            "row_count": int(d.row_count or 0),
            "perf_enabled": is_perf,
        }
        all_org.append(entry)
        if is_perf:
            available.append(entry)
    return available, all_org


def register_perf_eval_dataset(
    db: Session,
    user: User,
    dataset_id: str,
    *,
    field_mapping: Optional[dict[str, Optional[str]]] = None,
) -> dict[str, Any]:
    """Attaches an existing Warehouse Dataset to the Performance Evaluation module and auto-detects field mapping."""
    ds = db.query(Dataset).filter(
        Dataset.id == dataset_id,
        Dataset.organization_id == user.organization_id,
    ).first()
    if not ds:
        raise ValueError("دیتاست انتخاب‌شده در سازمان یافت نشد.")

    pj = dict(ds.profile_json or {})
    pj["perf_eval_enabled"] = True
    ds.profile_json = pj
    flag_modified(ds, "profile_json")

    cur_cfg = get_active_perf_config(db, user.organization_id, ds.id)
    mp = resolve_perf_field_mapping(db, ds, cur_cfg)
    detected_map = dict(mp.get("mapping") or {})
    if field_mapping:
        for k, v in field_mapping.items():
            if v:
                detected_map[k] = v

    existing_ds_cfg = (
        db.query(PerfEvalConfigVersion)
        .filter(
            PerfEvalConfigVersion.organization_id == user.organization_id,
            PerfEvalConfigVersion.dataset_id == ds.id,
            PerfEvalConfigVersion.is_active == True,
        )
        .first()
    )
    if not existing_ds_cfg or field_mapping:
        next_ver = int(cur_cfg.get("version_number") or 0) + 1
        if existing_ds_cfg:
            existing_ds_cfg.is_active = False
        new_cfg = PerfEvalConfigVersion(
            organization_id=user.organization_id,
            dataset_id=ds.id,
            version_number=next_ver,
            is_active=True,
            changelog=f"اتصال دیتاست «{ds.name}» به ارزیابی عملکرد",
            created_by=user.id,
            field_mapping_json=detected_map,
            weights_json=cur_cfg["weights"],
            thresholds_json=cur_cfg["thresholds"],
            working_calendar_json=cur_cfg["working_calendar"],
            office_to_deputy_map_json=cur_cfg["office_to_deputy_map"],
            status_mapping_json=cur_cfg["status_mapping"],
            completion_rule_json=cur_cfg["completion_rule"],
        )
        db.add(new_cfg)

    db.commit()
    cache_manager.invalidate_org(user.organization_id)
    available, all_org = list_perf_eval_datasets(db, user.organization_id)
    return {
        "dataset": {
            "id": ds.id,
            "name": ds.name,
            "warehouse_table": ds.warehouse_table,
            "row_count": int(ds.row_count or 0),
        },
        "detected_mapping": mp,
        "available_datasets": available,
        "all_datasets": all_org,
    }


def get_perf_eval_filter_options(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    mv = meta["mv_table"]
    f = filters or {}

    # Scope-enforced base WHERE without dimension narrowing for parent discovery, plus partial cascades
    scope_clauses, scope_params = _apply_scope_where(scope, f, enforce_requested=False)
    scope_where = " WHERE " + " AND ".join(scope_clauses) if scope_clauses else ""

    def _distinct(col: str, extra_clauses: list[str], extra_params: list[Any]) -> list[str]:
        all_c = list(scope_clauses) + list(extra_clauses)
        all_p = list(scope_params) + list(extra_params)
        w = " WHERE " + " AND ".join(all_c) if all_c else ""
        res = warehouse.execute_query(
            f'SELECT DISTINCT {col} AS v FROM "{mv}" {w} ORDER BY 1 LIMIT 500',
            all_p,
            limit=500,
        )
        return [str(r["v"]) for r in res["rows"] if r.get("v") is not None]

    # Cascading chain: deputy -> office -> assignee -> org_post -> process -> step -> activity_type
    dep_vals = [norm_py_text(v) for v in (f.get("deputies") or []) if norm_py_text(v)]
    off_vals = [norm_py_text(v) for v in (f.get("offices") or []) if norm_py_text(v)]
    proc_vals = [norm_py_text(v) for v in (f.get("processes") or []) if norm_py_text(v)]

    off_ec, off_ep = ([f"dep_resolved IN ({', '.join('?' for _ in dep_vals)})"], dep_vals) if dep_vals else ([], [])
    assg_ec, assg_ep = list(off_ec), list(off_ep)
    if off_vals:
        assg_ec.append(f"off_resolved IN ({', '.join('?' for _ in off_vals)})")
        assg_ep.extend(off_vals)
    step_ec, step_ep = ([f"process_k IN ({', '.join('?' for _ in proc_vals)})"], proc_vals) if proc_vals else ([], [])

    date_bounds = warehouse.execute_query(
        f'SELECT MIN(j_date_ent) AS j_min, MAX(j_date_ent) AS j_max, MIN(d_ent_local) AS g_min, MAX(d_ent_local) AS g_max FROM "{mv}" {scope_where}',
        scope_params,
        limit=1,
    )["rows"][0]

    datasets, all_org_datasets = list_perf_eval_datasets(db, user.organization_id)

    return {
        "dataset": {"id": ds.id, "name": ds.name, "warehouse_table": ds.warehouse_table, "row_count": ds.row_count},
        "available_datasets": datasets,
        "all_datasets": all_org_datasets,
        "scope": {
            "role_level": scope.role_level,
            "allowed_deputies": scope.allowed_deputies,
            "allowed_offices": scope.allowed_offices,
            "allowed_assignees": scope.allowed_assignees,
            "can_view_self": scope.can_view_self,
            "can_view_office": scope.can_view_office,
            "can_view_deputy": scope.can_view_deputy,
            "can_view_org": scope.can_view_org,
            "can_manage_settings": scope.can_manage_settings,
            "can_review_appeal": scope.can_review_appeal,
            "can_view_raw": scope.can_view_raw,
        },
        "options": {
            "deputies": [] if scope.role_level in ("regular_user", "office_manager") else _distinct("dep_resolved", [], []),
            "offices": [] if scope.role_level == "regular_user" else _distinct("off_resolved", off_ec, off_ep),
            "assignees": scope.allowed_assignees if scope.role_level == "regular_user" else _distinct("assg_norm", assg_ec, assg_ep),
            "org_posts": _distinct("post_norm", assg_ec, assg_ep),
            "processes": _distinct("process_k", [], []),
            "steps": _distinct("step_k", step_ec, step_ep),
            "activity_types": _distinct("act_type_norm", [], []) if meta["has_activity_type"] else [],
        },
        "capabilities": {
            "has_exited_at": meta["has_exited_at"],
            "has_deputy": meta["has_deputy"],
            "has_activity_type": meta["has_activity_type"],
            "historical_attribution_limited": meta["historical_attribution_limited"],
            "historical_attribution_note": meta["historical_attribution_note"],
        },
        "date_bounds": date_bounds,
        "metric_catalog": METRIC_CATALOG,
        "config_version": cfg["version_number"],
    }


# ---------------------------------------------------------------------------
# 6. Individual Performance Dashboard (§5)
# ---------------------------------------------------------------------------
def _perf_cache_key(user: User, ds: Dataset, meta: dict[str, Any], scope: PerfEvalUserScope, section: str, f: dict[str, Any]) -> str:
    return cache_manager.build_key(
        organization_id=user.organization_id,
        dataset_id=ds.id,
        data_version=int(getattr(ds, "version", 1) or 1),
        query_hash=cache_manager.hash_dict({"section": section, "mv": meta["mv_hash"]}),
        filter_hash=cache_manager.hash_dict(f),
        permission_hash=cache_manager.hash_dict({"scope": scope.scope_cache_key()}),
        dashboard_id="perf_eval",
        widget_id=section,
    )


def get_individual_dashboard(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_self:
        raise PermissionError("دسترسی مشاهده داشبورد فردی غیرفعال است.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    f = dict(filters or {})

    # Determine target person safely
    target_person = norm_py_text(f.get("person") or "")
    if scope.role_level == "regular_user":
        if target_person and target_person not in scope.allowed_assignees:
            raise PermissionError("دسترسی غیرمجاز: مشاهده کارنامه فرد دیگر مجاز نیست.")
        if not target_person and scope.allowed_assignees:
            target_person = scope.allowed_assignees[0]
            f["person"] = target_person
    elif not target_person:
        # Pick first assignee in allowed scope for manager/admin initial view
        sc_c, sc_p = _apply_scope_where(scope, f, enforce_requested=False)
        sc_w = " WHERE " + " AND ".join(sc_c) if sc_c else ""
        top_p = warehouse.execute_query(
            f'SELECT assg_norm, COUNT(*) AS c FROM "{meta["mv_table"]}" {sc_w} GROUP BY 1 ORDER BY c DESC LIMIT 1',
            sc_p,
            limit=1,
        )["rows"]
        if top_p:
            target_person = str(top_p[0]["assg_norm"])
            f["person"] = target_person

    cache_key = _perf_cache_key(user, ds, meta, scope, "individual", f)
    cached = cache_manager.get(cache_key)
    if cached:
        return cached

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    mv = meta["mv_table"]
    thr = cfg["thresholds"]
    snap_now = datetime.now(timezone.utc)
    snap_iso = snap_now.isoformat()
    eff_dwell_expr, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)
    near_r = float(thr.get("near_sla_ratio", 0.80))
    sev_r = float(thr.get("severe_sla_ratio", 2.00))

    # 12 KPIs SQL
    kpi_q = f"""
    WITH _base AS (SELECT * FROM "{mv}" {where_sql}),
    _case_ind AS (
        SELECT process_case_key, MAX(case_status) AS c_st
        FROM _base
        GROUP BY process_case_key
    )
    SELECT
        COUNT(*) AS total_activities,
        (SELECT COUNT(*) FROM _case_ind) AS unique_cases,
        (SELECT COUNT(*) FROM _case_ind WHERE c_st = 'finished') AS finished_cases,
        (SELECT COUNT(*) FROM _case_ind WHERE c_st = 'in_progress') AS in_progress_cases,
        AVG(wait_v) AS avg_wait_hours,
        MEDIAN(wait_v) AS median_wait_hours,
        QUANTILE_CONT(wait_v, 0.90) AS p90_wait_hours,
        COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
        COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
        COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS sla_breach_count,
        COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
        COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
        COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NULL) AS missing_sla_open_count,
        COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events,
        MAX(post_norm) AS org_post,
        MAX(off_resolved) AS office_name,
        MAX(dep_resolved) AS deputy_name
    FROM _base
    """
    k_row = warehouse.execute_query(kpi_q, params, limit=1)["rows"][0]
    tot_act = int(k_row.get("total_activities") or 0)
    uniq_cases = int(k_row.get("unique_cases") or 0)
    sla_eval = int(k_row.get("sla_eval_count") or 0)
    sla_ok = int(k_row.get("sla_ok_count") or 0)
    sla_br = int(k_row.get("sla_breach_count") or 0)
    sla_comp_pct = round((sla_ok / sla_eval) * 100.0, 1) if sla_eval > 0 else None
    sla_breach_pct = round((sla_br / sla_eval) * 100.0, 1) if sla_eval > 0 else None
    rework_rate = round((int(k_row.get("rework_events") or 0) / tot_act) * 100.0, 1) if tot_act > 0 else None
    fin_cases = int(k_row.get("finished_cases") or 0)
    comp_rate = round((fin_cases / uniq_cases) * 100.0, 1) if uniq_cases > 0 else None

    # Peer benchmark (with k-anonymity >= k_min & zero peer PII leakage)
    person_post = k_row.get("org_post")
    k_min = int(thr.get("k_anonymity_min", 3))
    peer_info = _compute_peer_benchmark(mv, meta, f, ctx, person_post, k_min)

    # Previous period comparison for component 5
    prev_from, prev_to = _previous_period_bounds(mv, meta, scope, f, ctx)
    prev_sla = None
    prev_med = None
    prev_ok = False
    if prev_from and prev_to:
        pw, pp, _ = _build_query_where(
            meta, scope, f, apply_time_filter=True, override_date_from=prev_from, override_date_to=prev_to, enforce_requested_scope=False
        )
        pr = warehouse.execute_query(
            f'SELECT COUNT(*) AS c, MEDIAN(wait_v) AS mw, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS se, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS ok FROM "{mv}" {pw}',
            pp,
            limit=1,
        )["rows"][0]
        if int(pr.get("c") or 0) >= int(thr.get("min_sample_events", 10)):
            prev_ok = True
            prev_med = _r(pr.get("mw"), 2)
            if int(pr.get("se") or 0) > 0:
                prev_sla = round((int(pr["ok"]) / int(pr["se"])) * 100.0, 1)

    score_res = compute_composite_score(
        event_count=tot_act,
        unique_cases=uniq_cases,
        sla_eval_count=sla_eval,
        sla_compliance_pct=sla_comp_pct,
        throughput_value=float(tot_act),
        peer_median_throughput=peer_info.get("peer_median_activities"),
        completion_rate_pct=comp_rate,
        overdue_active_count=int(k_row.get("overdue_active_count") or 0),
        overdue_eligible_count=int(k_row.get("overdue_eligible_count") or 0),
        rework_rate_pct=rework_rate,
        has_object_id=meta["has_object_id"],
        prev_sla_compliance_pct=prev_sla,
        prev_median_wait=prev_med,
        curr_median_wait=_r(k_row.get("median_wait_hours"), 2),
        prev_sample_ok=prev_ok,
        weights=cfg["weights"],
        thresholds=thr,
    )

    ym_col = ctx["ym_col"]
    # 10 Charts Queries
    # Charts 1, 2, 4, 9: monthly trend (activities, finished cases, wait stats, workload)
    monthly_rows = warehouse.execute_query(
        f"""
        SELECT
            COALESCE({ym_col}, 'نامشخص') AS month_ym,
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'finished') AS finished_cases,
            AVG(wait_v) AS avg_wait,
            MEDIAN(wait_v) AS median_wait,
            QUANTILE_CONT(wait_v, 0.90) AS p90_wait,
            COUNT(*) FILTER (WHERE st_b = 'in_progress') AS active_backlog
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY 1 ASC
        """,
        params,
        limit=120,
    )["rows"]

    # Chart 3: Inflow vs Outflow per Jalali month (flow-based on same non-date filters + cohort completion)
    flow_f = {k: v for k, v in f.items() if k not in ("date_from", "date_to")}
    fw, fp, _ = _build_query_where(meta, scope, flow_f, apply_time_filter=False, enforce_requested_scope=False)
    out_ym = "j_ym_ext" if meta["has_exited_at"] else "j_ym_evt"
    inflow_rows = warehouse.execute_query(
        f"""
        WITH _base AS (SELECT * FROM "{mv}" {fw}),
        _in AS (
            SELECT COALESCE(j_ym_ent, 'نامشخص') AS ym,
                   COUNT(*) AS inflow_count,
                   COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'finished') * 100.0 / NULLIF(COUNT(DISTINCT process_case_key), 0) AS cohort_completion_pct
            FROM _base GROUP BY 1
        ),
        _out AS (
            SELECT COALESCE({out_ym}, 'نامشخص') AS ym,
                   COUNT(*) FILTER (WHERE ext_ts IS NOT NULL OR st_b = 'finished') AS outflow_count
            FROM _base GROUP BY 1
        )
        SELECT COALESCE(i.ym, o.ym) AS month_ym,
               COALESCE(i.inflow_count, 0) AS inflow_count,
               COALESCE(o.outflow_count, 0) AS outflow_count,
               ROUND(COALESCE(i.cohort_completion_pct, 0), 1) AS cohort_completion_pct
        FROM _in i FULL OUTER JOIN _out o ON i.ym = o.ym
        ORDER BY 1 ASC
        """,
        fp,
        limit=120,
    )["rows"]

    # Chart 5 & Detail Table (10 cols): step metrics
    step_tbl_rows = warehouse.execute_query(
        f"""
        SELECT
            process_k AS process_name,
            step_k AS step_name,
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'finished') AS finished_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'in_progress') AS in_progress_cases,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours,
            ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
            ROUND(QUANTILE_CONT(wait_v, 0.90), 2) AS p90_wait_hours,
            ROUND(AVG(std_v), 2) AS avg_sla_hours,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_breach_pct
        FROM "{mv}" {where_sql}
        GROUP BY 1, 2
        ORDER BY activity_count DESC
        LIMIT 200
        """,
        params,
        limit=200,
    )["rows"]

    # Chart 6 & 7: SLA & share by process (and activity_type)
    proc_rows = warehouse.execute_query(
        f"""
        SELECT
            process_k AS process_name,
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_compliance_pct,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY activity_count DESC
        LIMIT 60
        """,
        params,
        limit=60,
    )["rows"]

    # Chart 8: Open cases dwell buckets (<4h, 4-24h, 1-3d, 3-7d, >7d, missing_entered)
    dwell_calc_only = f"GREATEST(0.0, EXTRACT(EPOCH FROM (TIMESTAMPTZ '{snap_iso}' - ent_ts)) / 3600.0)"
    dwell_rows = warehouse.execute_query(
        f"""
        SELECT
            CASE
                WHEN ent_ts IS NULL THEN 'بدون تاریخ ورود'
                WHEN ({dwell_calc_only}) < 4 THEN 'کمتر از ۴ ساعت'
                WHEN ({dwell_calc_only}) < 24 THEN '۴ تا ۲۴ ساعت'
                WHEN ({dwell_calc_only}) < 72 THEN '۱ تا ۳ روز'
                WHEN ({dwell_calc_only}) <= 168 THEN '۳ تا ۷ روز'
                ELSE 'بیش از ۷ روز'
            END AS bucket,
            COUNT(*) AS count
        FROM "{mv}" {where_sql} {"AND" if where_sql else "WHERE"} st_b = 'in_progress'
        GROUP BY 1
        """,
        params,
        limit=10,
    )["rows"]

    dq = compute_perf_data_quality(mv, meta, where_sql, params, ctx["ts_col"])

    payload = {
        "snapshot_at": snap_iso,
        "time_basis": ctx["time_basis"],
        "entity": {
            "person": target_person or "همه افراد مجاز",
            "org_post": k_row.get("org_post"),
            "office_name": k_row.get("office_name"),
            "deputy_name": k_row.get("deputy_name"),
        },
        "kpis": {
            "total_activities": tot_act,
            "unique_cases": uniq_cases,
            "finished_cases": fin_cases,
            "in_progress_cases": int(k_row.get("in_progress_cases") or 0),
            "completion_rate_pct": comp_rate,
            "avg_wait_hours": _r(k_row.get("avg_wait_hours"), 2),
            "median_wait_hours": _r(k_row.get("median_wait_hours"), 2),
            "p90_wait_hours": _r(k_row.get("p90_wait_hours"), 2),
            "sla_compliance_pct": sla_comp_pct,
            "sla_breach_pct": sla_breach_pct,
            "overdue_active_count": int(k_row.get("overdue_active_count") or 0),
            "missing_sla_open_count": int(k_row.get("missing_sla_open_count") or 0),
            "rework_rate_pct": rework_rate,
            "perf_score": score_res["score"],
        },
        "score_details": score_res,
        "charts": {
            "monthly_trend": [
                {
                    "month": r["month_ym"],
                    "activity_count": int(r["activity_count"] or 0),
                    "finished_cases": int(r["finished_cases"] or 0),
                    "avg_wait_hours": _r(r["avg_wait"], 2),
                    "median_wait_hours": _r(r["median_wait"], 2),
                    "p90_wait_hours": _r(r["p90_wait"], 2),
                    "active_backlog": int(r["active_backlog"] or 0),
                }
                for r in monthly_rows
            ],
            "inflow_outflow": inflow_rows,
            "step_wait_vs_sla": [
                {
                    "step_name": r["step_name"],
                    "avg_wait_hours": _r(r["avg_wait_hours"], 2),
                    "avg_sla_hours": _r(r["avg_sla_hours"], 2),
                    "activity_count": int(r["activity_count"] or 0),
                }
                for r in step_tbl_rows[:20]
            ],
            "process_sla_and_share": proc_rows,
            "open_dwell_buckets": dwell_rows,
            "peer_benchmark": peer_info,
        },
        "detail_table": step_tbl_rows,
        "data_quality": dq,
        "metric_catalog": METRIC_CATALOG,
    }
    cache_manager.set(cache_key, payload, ttl_seconds=120)
    return payload


def _compute_peer_benchmark(
    mv: str,
    meta: dict[str, Any],
    filters: dict[str, Any],
    ctx: dict[str, Any],
    person_post: Optional[str],
    k_min: int,
) -> dict[str, Any]:
    """Computes anonymous peer-group averages strictly respecting k-anonymity (>= k_min)."""
    if not person_post or person_post == "سمت نامشخص":
        return {"suppressed": True, "k_anonymity_ok": False, "reason_fa": "پست سازمانی برای تعیین گروه هم‌رده مشخص نیست.", "peer_count": 0}

    clauses = ["post_norm = ?", "assg_norm != 'تخصیص‌نیافته'"]
    params: list[Any] = [person_post]
    ts_col = ctx["ts_col"]
    if ctx.get("dt_from"):
        clauses.append(f"{ts_col} >= ?")
        params.append(ctx["dt_from"])
    if ctx.get("dt_to"):
        clauses.append(f"{ts_col} <= ?")
        params.append(ctx["dt_to"])
    procs = [norm_py_text(p) for p in (filters.get("processes") or []) if norm_py_text(p)]
    if procs:
        clauses.append(f"process_k IN ({', '.join('?' for _ in procs)})")
        params.extend(procs)

    w = " WHERE " + " AND ".join(clauses)
    rows = warehouse.execute_query(
        f"""
        WITH _per_actor AS (
            SELECT
                assg_norm,
                COUNT(*) AS act_cnt,
                AVG(wait_v) AS avg_w,
                MEDIAN(wait_v) AS med_w,
                COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0) AS sla_pct,
                COUNT(DISTINCT CASE WHEN case_status = 'finished' THEN process_case_key END) * 100.0 / NULLIF(COUNT(DISTINCT process_case_key), 0) AS comp_pct
            FROM "{mv}" {w}
            GROUP BY assg_norm
        )
        SELECT
            COUNT(*) AS peer_count,
            AVG(act_cnt) AS peer_avg_activities,
            MEDIAN(act_cnt) AS peer_median_activities,
            AVG(avg_w) AS peer_avg_wait,
            MEDIAN(med_w) AS peer_median_wait,
            AVG(sla_pct) AS peer_avg_sla_pct,
            AVG(comp_pct) AS peer_avg_comp_pct
        FROM _per_actor
        """,
        params,
        limit=1,
    )["rows"][0]

    peer_count = int(rows.get("peer_count") or 0)
    if peer_count < k_min:
        return {
            "suppressed": True,
            "k_anonymity_ok": False,
            "peer_count": peer_count,
            "k_min": k_min,
            "org_post": person_post,
            "reason_fa": f"برای حفظ حریم خصوصی (k-anonymity >= {k_min}) میانگین گروه هم‌رده با تعداد کمتر از {k_min} نفر نمایش داده نمی‌شود.",
        }
    return {
        "suppressed": False,
        "k_anonymity_ok": True,
        "peer_count": peer_count,
        "k_min": k_min,
        "org_post": person_post,
        "peer_avg_activities": _r(rows.get("peer_avg_activities"), 1),
        "peer_median_activities": _r(rows.get("peer_median_activities"), 1),
        "peer_avg_wait_hours": _r(rows.get("peer_avg_wait"), 2),
        "peer_median_wait_hours": _r(rows.get("peer_median_wait"), 2),
        "peer_avg_sla_compliance_pct": _r(rows.get("peer_avg_sla_pct"), 1),
        "peer_sla_compliance_pct": _r(rows.get("peer_avg_sla_pct"), 1),
        "peer_completion_rate_pct": _r(rows.get("peer_avg_comp_pct"), 1),
    }


# ---------------------------------------------------------------------------
# 7. Office Performance Dashboard (§6)
# ---------------------------------------------------------------------------
def get_office_dashboard(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_office:
        raise PermissionError("دسترسی غیرمجاز: مشاهده داشبورد دفتر برای نقش شما مجاز نیست.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    f = dict(filters or {})

    target_office = norm_py_text(f.get("office") or "")
    if scope.role_level == "office_manager":
        if target_office and target_office not in scope.allowed_offices:
            raise PermissionError("دسترسی غیرمجاز: دفتر انتخاب‌شده خارج از محدوده شماست.")
        if not target_office and scope.allowed_offices:
            target_office = scope.allowed_offices[0]
            f["office"] = target_office
    elif not target_office:
        sc_c, sc_p = _apply_scope_where(scope, f, enforce_requested=False)
        sc_w = " WHERE " + " AND ".join(sc_c) if sc_c else ""
        top_o = warehouse.execute_query(
            f'SELECT off_resolved, COUNT(*) AS c FROM "{meta["mv_table"]}" {sc_w} GROUP BY 1 ORDER BY c DESC LIMIT 1',
            sc_p,
            limit=1,
        )["rows"]
        if top_o:
            target_office = str(top_o[0]["off_resolved"])
            f["office"] = target_office

    cache_key = _perf_cache_key(user, ds, meta, scope, "office", f)
    cached = cache_manager.get(cache_key)
    if cached:
        return cached

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    mv = meta["mv_table"]
    thr = cfg["thresholds"]
    snap_iso = datetime.now(timezone.utc).isoformat()
    _, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)

    k_row = warehouse.execute_query(
        f"""
        WITH _base AS (SELECT * FROM "{mv}" {where_sql}),
        _c AS (SELECT process_case_key, MAX(case_status) AS c_st FROM _base GROUP BY 1)
        SELECT
            COUNT(DISTINCT assg_norm) FILTER (WHERE assg_norm != 'تخصیص‌نیافته') AS active_staff,
            COUNT(*) AS total_activities,
            (SELECT COUNT(*) FROM _c) AS unique_cases,
            (SELECT COUNT(*) FROM _c WHERE c_st = 'finished') AS finished_cases,
            AVG(wait_v) AS avg_wait_hours,
            MEDIAN(wait_v) AS median_wait_hours,
            QUANTILE_CONT(wait_v, 0.90) AS p90_wait_hours,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
            COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events,
            MAX(dep_resolved) AS deputy_name
        FROM _base
        """,
        params,
        limit=1,
    )["rows"][0]

    tot_act = int(k_row.get("total_activities") or 0)
    uniq_cases = int(k_row.get("unique_cases") or 0)
    fin_cases = int(k_row.get("finished_cases") or 0)
    sla_eval = int(k_row.get("sla_eval_count") or 0)
    sla_ok = int(k_row.get("sla_ok_count") or 0)
    sla_comp_pct = round((sla_ok / sla_eval) * 100.0, 1) if sla_eval > 0 else None
    comp_rate = round((fin_cases / uniq_cases) * 100.0, 1) if uniq_cases > 0 else None
    rework_rate = round((int(k_row.get("rework_events") or 0) / tot_act) * 100.0, 1) if tot_act > 0 else None

    # Staff matrix (respecting mask_individual_names if report_viewer policy sets it)
    staff_rows = warehouse.execute_query(
        f"""
        SELECT
            assg_norm AS assignee_name,
            MAX(post_norm) AS org_post,
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'in_progress') AS in_progress_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'finished') AS finished_cases,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours,
            ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
            COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY activity_count DESC
        LIMIT 200
        """,
        params,
        limit=200,
    )["rows"]

    staff_matrix: list[dict[str, Any]] = []
    staff_loads: list[float] = []
    for idx, sr in enumerate(staff_rows, start=1):
        s_act = int(sr.get("activity_count") or 0)
        s_uc = int(sr.get("unique_cases") or 0)
        s_se = int(sr.get("sla_eval_count") or 0)
        s_ok = int(sr.get("sla_ok_count") or 0)
        s_sla_pct = round((s_ok / s_se) * 100.0, 1) if s_se > 0 else None
        s_comp = round((int(sr.get("finished_cases") or 0) / s_uc) * 100.0, 1) if s_uc > 0 else None
        s_rew = round((int(sr.get("rework_events") or 0) / s_act) * 100.0, 1) if s_act > 0 else None
        sc = compute_composite_score(
            event_count=s_act,
            unique_cases=s_uc,
            sla_eval_count=s_se,
            sla_compliance_pct=s_sla_pct,
            throughput_value=float(s_act),
            peer_median_throughput=None,
            completion_rate_pct=s_comp,
            overdue_active_count=int(sr.get("overdue_active_count") or 0),
            overdue_eligible_count=int(sr.get("overdue_eligible_count") or 0),
            rework_rate_pct=s_rew,
            has_object_id=meta["has_object_id"],
            prev_sla_compliance_pct=None,
            prev_median_wait=None,
            curr_median_wait=_r(sr.get("median_wait_hours"), 2),
            prev_sample_ok=False,
            weights=cfg["weights"],
            thresholds=thr,
        )
        disp_name = f"کارشناس #{idx}" if scope.mask_individual_names else sr["assignee_name"]
        if sr["assignee_name"] != "تخصیص‌نیافته":
            staff_loads.append(float(s_act))
        staff_matrix.append({
            "assignee_name": disp_name,
            "raw_assignee_name": None if scope.mask_individual_names else sr["assignee_name"],
            "org_post": sr["org_post"],
            "activity_count": s_act,
            "unique_cases": s_uc,
            "in_progress_cases": int(sr.get("in_progress_cases") or 0),
            "finished_cases": int(sr.get("finished_cases") or 0),
            "avg_wait_hours": _r(sr["avg_wait_hours"], 2),
            "median_wait_hours": _r(sr["median_wait_hours"], 2),
            "sla_compliance_pct": s_sla_pct,
            "overdue_active_count": int(sr.get("overdue_active_count") or 0),
            "perf_score": sc["score"],
            "confidence_fa": sc["confidence_fa"],
        })

    imbalance = compute_gini_and_imbalance(staff_loads)

    # Previous period comparison (for office score & period change KPI)
    prev_from, prev_to = _previous_period_bounds(mv, meta, scope, f, ctx)
    prev_sla = None
    prev_med = None
    prev_ok = False
    period_change_pct = None
    if prev_from and prev_to:
        pw, pp, _ = _build_query_where(
            meta, scope, f, apply_time_filter=True, override_date_from=prev_from, override_date_to=prev_to, enforce_requested_scope=False
        )
        pr = warehouse.execute_query(
            f'SELECT COUNT(*) AS c, MEDIAN(wait_v) AS mw, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS se, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS ok FROM "{mv}" {pw}',
            pp,
            limit=1,
        )["rows"][0]
        if int(pr.get("c") or 0) >= int(thr.get("min_sample_events", 10)):
            prev_ok = True
            prev_med = _r(pr.get("mw"), 2)
            if int(pr.get("se") or 0) > 0:
                prev_sla = round((int(pr["ok"]) / int(pr["se"])) * 100.0, 1)
                if sla_comp_pct is not None:
                    period_change_pct = round(sla_comp_pct - prev_sla, 1)

    # Volume-weighted office composite score (computed directly from office aggregates, NOT unweighted mean of staff!)
    off_score = compute_composite_score(
        event_count=tot_act,
        unique_cases=uniq_cases,
        sla_eval_count=sla_eval,
        sla_compliance_pct=sla_comp_pct,
        throughput_value=float(tot_act),
        peer_median_throughput=None,
        completion_rate_pct=comp_rate,
        overdue_active_count=int(k_row.get("overdue_active_count") or 0),
        overdue_eligible_count=int(k_row.get("overdue_eligible_count") or 0),
        rework_rate_pct=rework_rate,
        has_object_id=meta["has_object_id"],
        prev_sla_compliance_pct=prev_sla,
        prev_median_wait=prev_med,
        curr_median_wait=_r(k_row.get("median_wait_hours"), 2),
        prev_sample_ok=prev_ok,
        weights=cfg["weights"],
        thresholds=thr,
    )

    ym_col = ctx["ym_col"]
    monthly_rows = warehouse.execute_query(
        f"""
        SELECT
            COALESCE({ym_col}, 'نامشخص') AS month_ym,
            COUNT(*) AS activity_count,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_compliance_pct,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY 1 ASC
        """,
        params,
        limit=120,
    )["rows"]

    proc_dist = warehouse.execute_query(
        f'SELECT process_k AS process_name, COUNT(*) AS activity_count, COUNT(DISTINCT process_case_key) AS unique_cases FROM "{mv}" {where_sql} GROUP BY 1 ORDER BY 2 DESC LIMIT 40',
        params,
        limit=40,
    )["rows"]

    step_bottlenecks = warehouse.execute_query(
        f"""
        SELECT
            step_k AS step_name,
            COUNT(*) AS activity_count,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours,
            ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
            ROUND(AVG(std_v), 2) AS avg_sla_hours,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_breach_pct,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY COALESCE(sla_breach_pct, 0) DESC, activity_count DESC
        LIMIT 30
        """,
        params,
        limit=30,
    )["rows"]

    # Anonymous org/deputy average comparison (respects k >= 3 offices)
    org_avg_rows = warehouse.execute_query(
        f"""
        WITH _per_off AS (
            SELECT off_resolved,
                   COUNT(*) AS act_cnt,
                   AVG(wait_v) AS avg_w,
                   COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0) AS sla_pct
            FROM "{mv}"
            GROUP BY off_resolved
        )
        SELECT COUNT(*) AS office_count, ROUND(AVG(act_cnt), 1) AS avg_activities, ROUND(AVG(avg_w), 2) AS avg_wait, ROUND(AVG(sla_pct), 1) AS avg_sla_pct
        FROM _per_off
        """,
        [],
        limit=1,
    )["rows"][0]

    dq = compute_perf_data_quality(mv, meta, where_sql, params, ctx["ts_col"])
    payload = {
        "snapshot_at": snap_iso,
        "time_basis": ctx["time_basis"],
        "entity": {"office_name": target_office or "همه دفاتر مجاز", "deputy_name": k_row.get("deputy_name")},
        "kpis": {
            "active_staff": int(k_row.get("active_staff") or 0),
            "total_activities": tot_act,
            "unique_cases": uniq_cases,
            "completion_rate_pct": comp_rate,
            "avg_wait_hours": _r(k_row.get("avg_wait_hours"), 2),
            "median_wait_hours": _r(k_row.get("median_wait_hours"), 2),
            "p90_wait_hours": _r(k_row.get("p90_wait_hours"), 2),
            "sla_compliance_pct": sla_comp_pct,
            "overdue_active_count": int(k_row.get("overdue_active_count") or 0),
            "perf_score": off_score["score"],
            "period_change_pct": period_change_pct,
            "workload_gini": imbalance["gini"],
            "workload_imbalance_ratio": imbalance["max_to_median_ratio"],
        },
        "score_details": off_score,
        "charts": {
            "staff_comparison": staff_matrix[:30],
            "monthly_trend": monthly_rows,
            "process_distribution": proc_dist,
            "step_bottlenecks": step_bottlenecks,
            "org_office_benchmark": org_avg_rows,
        },
        "staff_matrix": staff_matrix,
        "data_quality": dq,
        "metric_catalog": METRIC_CATALOG,
    }
    cache_manager.set(cache_key, payload, ttl_seconds=120)
    return payload


# ---------------------------------------------------------------------------
# 8. Deputy Performance Dashboard (§7)
# ---------------------------------------------------------------------------
def get_deputy_dashboard(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_deputy:
        raise PermissionError("دسترسی غیرمجاز: مشاهده داشبورد معاونت برای نقش شما مجاز نیست.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    f = dict(filters or {})

    target_deputy = norm_py_text(f.get("deputy") or "")
    if scope.role_level == "deputy_manager":
        if target_deputy and target_deputy not in scope.allowed_deputies:
            raise PermissionError("دسترسی غیرمجاز: معاونت انتخاب‌شده خارج از محدوده شماست.")
        if not target_deputy and scope.allowed_deputies:
            target_deputy = scope.allowed_deputies[0]
            f["deputy"] = target_deputy
    elif not target_deputy:
        sc_c, sc_p = _apply_scope_where(scope, f, enforce_requested=False)
        sc_w = " WHERE " + " AND ".join(sc_c) if sc_c else ""
        top_d = warehouse.execute_query(
            f'SELECT dep_resolved, COUNT(*) AS c FROM "{meta["mv_table"]}" {sc_w} GROUP BY 1 ORDER BY c DESC LIMIT 1',
            sc_p,
            limit=1,
        )["rows"]
        if top_d:
            target_deputy = str(top_d[0]["dep_resolved"])
            f["deputy"] = target_deputy

    cache_key = _perf_cache_key(user, ds, meta, scope, "deputy", f)
    cached = cache_manager.get(cache_key)
    if cached:
        return cached

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    mv = meta["mv_table"]
    thr = cfg["thresholds"]
    snap_iso = datetime.now(timezone.utc).isoformat()
    _, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)

    k_row = warehouse.execute_query(
        f"""
        WITH _base AS (SELECT * FROM "{mv}" {where_sql}),
        _c AS (SELECT process_case_key, MAX(case_status) AS c_st FROM _base GROUP BY 1)
        SELECT
            COUNT(DISTINCT off_resolved) AS office_count,
            COUNT(DISTINCT assg_norm) FILTER (WHERE assg_norm != 'تخصیص‌نیافته') AS active_staff,
            COUNT(*) AS total_activities,
            (SELECT COUNT(*) FROM _c) AS unique_cases,
            (SELECT COUNT(*) FROM _c WHERE c_st = 'finished') AS finished_cases,
            AVG(wait_v) AS avg_wait_hours,
            MEDIAN(wait_v) AS median_wait_hours,
            QUANTILE_CONT(wait_v, 0.90) AS p90_wait_hours,
            SUM(wait_v) AS total_wait_hours,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
            COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events
        FROM _base
        """,
        params,
        limit=1,
    )["rows"][0]

    tot_act = int(k_row.get("total_activities") or 0)
    uniq_cases = int(k_row.get("unique_cases") or 0)
    fin_cases = int(k_row.get("finished_cases") or 0)
    sla_eval = int(k_row.get("sla_eval_count") or 0)
    sla_ok = int(k_row.get("sla_ok_count") or 0)
    sla_comp_pct = round((sla_ok / sla_eval) * 100.0, 1) if sla_eval > 0 else None
    comp_rate = round((fin_cases / uniq_cases) * 100.0, 1) if uniq_cases > 0 else None
    rework_rate = round((int(k_row.get("rework_events") or 0) / tot_act) * 100.0, 1) if tot_act > 0 else None
    total_wait_sum = float(k_row.get("total_wait_hours") or 0.0)

    dep_score = compute_composite_score(
        event_count=tot_act,
        unique_cases=uniq_cases,
        sla_eval_count=sla_eval,
        sla_compliance_pct=sla_comp_pct,
        throughput_value=float(tot_act),
        peer_median_throughput=None,
        completion_rate_pct=comp_rate,
        overdue_active_count=int(k_row.get("overdue_active_count") or 0),
        overdue_eligible_count=int(k_row.get("overdue_eligible_count") or 0),
        rework_rate_pct=rework_rate,
        has_object_id=meta["has_object_id"],
        prev_sla_compliance_pct=None,
        prev_median_wait=None,
        curr_median_wait=_r(k_row.get("median_wait_hours"), 2),
        prev_sample_ok=False,
        weights=cfg["weights"],
        thresholds=thr,
    )

    # Subordinate offices table & charts
    off_rows = warehouse.execute_query(
        f"""
        SELECT
            off_resolved AS office_name,
            COUNT(DISTINCT assg_norm) FILTER (WHERE assg_norm != 'تخصیص‌نیافته') AS active_staff,
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            COUNT(DISTINCT process_case_key) FILTER (WHERE case_status = 'finished') AS finished_cases,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours,
            ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
            ROUND(QUANTILE_CONT(wait_v, 0.90), 2) AS p90_wait_hours,
            SUM(wait_v) AS sum_wait_hours,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
            COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY activity_count DESC
        LIMIT 100
        """,
        params,
        limit=100,
    )["rows"]

    # Per-office staff workload counts for imbalance analysis
    st_load_rows = warehouse.execute_query(
        f'SELECT off_resolved AS office_name, assg_norm, COUNT(*) AS cnt FROM "{mv}" {where_sql} GROUP BY 1, 2',
        params,
        limit=2000,
    )["rows"]
    loads_by_office: dict[str, list[float]] = {}
    for r in st_load_rows:
        if r["assg_norm"] != "تخصیص‌نیافته":
            loads_by_office.setdefault(r["office_name"], []).append(float(r["cnt"] or 0))

    offices_table: list[dict[str, Any]] = []
    for r in off_rows:
        oname = r["office_name"]
        o_act = int(r.get("activity_count") or 0)
        o_uc = int(r.get("unique_cases") or 0)
        o_se = int(r.get("sla_eval_count") or 0)
        o_ok = int(r.get("sla_ok_count") or 0)
        o_sla = round((o_ok / o_se) * 100.0, 1) if o_se > 0 else None
        o_comp = round((int(r.get("finished_cases") or 0) / o_uc) * 100.0, 1) if o_uc > 0 else None
        o_rew = round((int(r.get("rework_events") or 0) / o_act) * 100.0, 1) if o_act > 0 else None
        osc = compute_composite_score(
            event_count=o_act,
            unique_cases=o_uc,
            sla_eval_count=o_se,
            sla_compliance_pct=o_sla,
            throughput_value=float(o_act),
            peer_median_throughput=None,
            completion_rate_pct=o_comp,
            overdue_active_count=int(r.get("overdue_active_count") or 0),
            overdue_eligible_count=int(r.get("overdue_eligible_count") or 0),
            rework_rate_pct=o_rew,
            has_object_id=meta["has_object_id"],
            prev_sla_compliance_pct=None,
            prev_median_wait=None,
            curr_median_wait=_r(r.get("median_wait_hours"), 2),
            prev_sample_ok=False,
            weights=cfg["weights"],
            thresholds=thr,
        )
        imb = compute_gini_and_imbalance(loads_by_office.get(oname, []))
        delay_share = round((float(r.get("sum_wait_hours") or 0.0) / total_wait_sum) * 100.0, 1) if total_wait_sum > 0 else 0.0
        needs_support = bool((o_sla is not None and o_sla < 70.0) or int(r.get("overdue_active_count") or 0) >= 3 or (imb["max_to_median_ratio"] or 0) >= 2.2)
        offices_table.append({
            "office_name": oname,
            "active_staff": int(r.get("active_staff") or 0),
            "activity_count": o_act,
            "unique_cases": o_uc,
            "completion_rate_pct": o_comp,
            "avg_wait_hours": _r(r.get("avg_wait_hours"), 2),
            "median_wait_hours": _r(r.get("median_wait_hours"), 2),
            "p90_wait_hours": _r(r.get("p90_wait_hours"), 2),
            "sla_compliance_pct": o_sla,
            "overdue_active_count": int(r.get("overdue_active_count") or 0),
            "delay_share_pct": delay_share,
            "workload_imbalance_ratio": imb["max_to_median_ratio"],
            "workload_gini": imb["gini"],
            "perf_score": osc["score"],
            "confidence_fa": osc["confidence_fa"],
            "needs_support": needs_support,
        })

    ym_col = ctx["ym_col"]
    monthly_rows = warehouse.execute_query(
        f"""
        SELECT
            COALESCE({ym_col}, 'نامشخص') AS month_ym,
            COUNT(*) AS activity_count,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_compliance_pct,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours
        FROM "{mv}" {where_sql}
        GROUP BY 1
        ORDER BY 1 ASC
        """,
        params,
        limit=120,
    )["rows"]

    proc_dist = warehouse.execute_query(
        f'SELECT process_k AS process_name, COUNT(*) AS activity_count, COUNT(DISTINCT process_case_key) AS unique_cases FROM "{mv}" {where_sql} GROUP BY 1 ORDER BY 2 DESC LIMIT 40',
        params,
        limit=40,
    )["rows"]

    dq = compute_perf_data_quality(mv, meta, where_sql, params, ctx["ts_col"])
    payload = {
        "snapshot_at": snap_iso,
        "time_basis": ctx["time_basis"],
        "entity": {"deputy_name": target_deputy or "همه معاونت‌های مجاز"},
        "kpis": {
            "office_count": int(k_row.get("office_count") or 0),
            "active_staff": int(k_row.get("active_staff") or 0),
            "total_activities": tot_act,
            "unique_cases": uniq_cases,
            "completion_rate_pct": comp_rate,
            "avg_wait_hours": _r(k_row.get("avg_wait_hours"), 2),
            "median_wait_hours": _r(k_row.get("median_wait_hours"), 2),
            "p90_wait_hours": _r(k_row.get("p90_wait_hours"), 2),
            "sla_compliance_pct": sla_comp_pct,
            "overdue_active_count": int(k_row.get("overdue_active_count") or 0),
            "perf_score": dep_score["score"],
        },
        "score_details": dep_score,
        "charts": {
            "office_comparison": offices_table,
            "monthly_trend": monthly_rows,
            "process_distribution": proc_dist,
            "delay_share_by_office": [{"office_name": o["office_name"], "delay_share_pct": o["delay_share_pct"]} for o in offices_table],
            "offices_needing_support": [o for o in offices_table if o["needs_support"]],
        },
        "offices_table": offices_table,
        "data_quality": dq,
        "metric_catalog": METRIC_CATALOG,
    }
    cache_manager.set(cache_key, payload, ttl_seconds=120)
    return payload


# ---------------------------------------------------------------------------
# 9. Comparison Workspace (§8 — 6 Scenarios x 7 Criteria + Comparability Guard)
# ---------------------------------------------------------------------------
def get_comparison_analytics(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    scenario: str = "offices",
    targets: Optional[list[str]] = None,
    filters: Optional[dict[str, Any]] = None,
    period_a: Optional[dict[str, str]] = None,
    period_b: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_compare:
        raise PermissionError("دسترسی مقایسه عملکرد برای نقش شما غیرفعال است.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    mv = meta["mv_table"]
    f = dict(filters or {})
    thr = cfg["thresholds"]
    snap_iso = datetime.now(timezone.utc).isoformat()
    _, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)

    # Strict role-based scenario authorization
    if scope.role_level == "regular_user":
        if scenario not in ("self_vs_peer", "two_periods"):
            raise PermissionError("دسترسی غیرمجاز: کاربر عادی فقط مجاز به مقایسه با میانگین ناشناس هم‌رده‌ها یا مقایسه دو بازه خود است.")
    elif scope.role_level == "office_manager":
        if scenario in ("deputies", "offices") and len([t for t in (targets or []) if t not in scope.allowed_offices]) > 0:
            raise PermissionError("دسترسی غیرمجاز: مدیر دفتر مجاز به مقایسه دفاتر دیگر یا معاونت‌ها نیست.")
    elif scope.role_level == "deputy_manager":
        if scenario == "deputies" and len([t for t in (targets or []) if t not in scope.allowed_deputies]) > 0:
            raise PermissionError("دسترسی غیرمجاز: مدیر معاونت مجاز به مقایسه با سایر معاونت‌ها نیست.")

    def _eval_slice(slice_label: str, slice_filters: dict[str, Any], enforce_req: bool = True) -> dict[str, Any]:
        w, p, c = _build_query_where(meta, scope, slice_filters, apply_time_filter=True, enforce_requested_scope=enforce_req)
        r = warehouse.execute_query(
            f"""
            WITH _base AS (SELECT * FROM "{mv}" {w}),
            _c AS (SELECT process_case_key, MAX(case_status) AS c_st FROM _base GROUP BY 1)
            SELECT
                COUNT(*) AS activity_count,
                (SELECT COUNT(*) FROM _c) AS unique_cases,
                (SELECT COUNT(*) FROM _c WHERE c_st = 'finished') AS finished_cases,
                ROUND(AVG(wait_v), 2) AS avg_wait_hours,
                ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
                ROUND(QUANTILE_CONT(wait_v, 0.90), 2) AS p90_wait_hours,
                COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
                COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
                COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
                COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL) AS overdue_eligible_count,
                COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events,
                MAX(post_norm) AS org_post
            FROM _base
            """,
            p,
            limit=1,
        )["rows"][0]
        procs_r = warehouse.execute_query(f'SELECT DISTINCT process_k FROM "{mv}" {w}', p, limit=100)["rows"]
        act = int(r.get("activity_count") or 0)
        uc = int(r.get("unique_cases") or 0)
        se = int(r.get("sla_eval_count") or 0)
        ok = int(r.get("sla_ok_count") or 0)
        sla_pct = round((ok / se) * 100.0, 1) if se > 0 else None
        comp_pct = round((int(r.get("finished_cases") or 0) / uc) * 100.0, 1) if uc > 0 else None
        rew_pct = round((int(r.get("rework_events") or 0) / act) * 100.0, 1) if act > 0 else None
        ov_elig = int(r.get("overdue_eligible_count") or 0)
        ov_act = int(r.get("overdue_active_count") or 0)
        ov_pct = round((ov_act / ov_elig) * 100.0, 1) if ov_elig > 0 else (0.0 if se > 0 else None)
        sc = compute_composite_score(
            event_count=act,
            unique_cases=uc,
            sla_eval_count=se,
            sla_compliance_pct=sla_pct,
            throughput_value=float(act),
            peer_median_throughput=None,
            completion_rate_pct=comp_pct,
            overdue_active_count=ov_act,
            overdue_eligible_count=ov_elig,
            rework_rate_pct=rew_pct,
            has_object_id=meta["has_object_id"],
            prev_sla_compliance_pct=None,
            prev_median_wait=None,
            curr_median_wait=_r(r.get("median_wait_hours"), 2),
            prev_sample_ok=False,
            weights=cfg["weights"],
            thresholds=thr,
        )
        return {
            "label": slice_label,
            "activity_count": act,
            "unique_cases": uc,
            "completion_rate_pct": comp_pct,
            "avg_wait_hours": _r(r.get("avg_wait_hours"), 2),
            "median_wait_hours": _r(r.get("median_wait_hours"), 2),
            "p90_wait_hours": _r(r.get("p90_wait_hours"), 2),
            "sla_compliance_pct": sla_pct,
            "overdue_rate_pct": ov_pct,
            "overdue_active_count": ov_act,
            "perf_score": sc["score"],
            "confidence_fa": sc["confidence_fa"],
            "sla_coverage_pct": sc["sla_coverage_pct"],
            "processes": [str(pr["process_k"]) for pr in procs_r],
            "org_post": r.get("org_post"),
            "event_count": act,
        }

    items: list[dict[str, Any]] = []
    if scenario == "two_periods":
        pa = period_a or {}
        pb = period_b or {}
        f_a = {**f, "date_from": pa.get("date_from"), "date_to": pa.get("date_to")}
        f_b = {**f, "date_from": pb.get("date_from"), "date_to": pb.get("date_to")}
        items.append(_eval_slice("دوره اول", f_a))
        items.append(_eval_slice("دوره دوم", f_b))
    elif scenario == "self_vs_peer":
        ind = get_individual_dashboard(db, user, dataset_id=ds.id, filters=f)
        k = ind["kpis"]
        pb = ind["charts"]["peer_benchmark"]
        items.append({
            "label": ind["entity"]["person"],
            "activity_count": k["total_activities"],
            "unique_cases": k["unique_cases"],
            "completion_rate_pct": k["completion_rate_pct"],
            "avg_wait_hours": k["avg_wait_hours"],
            "median_wait_hours": k["median_wait_hours"],
            "p90_wait_hours": k["p90_wait_hours"],
            "sla_compliance_pct": k["sla_compliance_pct"],
            "overdue_rate_pct": None,
            "overdue_active_count": k["overdue_active_count"],
            "perf_score": k["perf_score"],
            "confidence_fa": ind["score_details"]["confidence_fa"],
            "sla_coverage_pct": ind["score_details"]["sla_coverage_pct"],
            "processes": [p["process_name"] for p in ind["charts"]["process_sla_and_share"]],
            "org_post": ind["entity"]["org_post"],
            "event_count": k["total_activities"],
        })
        if not pb.get("suppressed"):
            items.append({
                "label": f"میانگین ناشناس هم‌رده‌ها ({pb.get('peer_count')} نفر)",
                "activity_count": pb.get("peer_avg_activities"),
                "unique_cases": None,
                "completion_rate_pct": None,
                "avg_wait_hours": pb.get("peer_avg_wait_hours"),
                "median_wait_hours": pb.get("peer_median_wait_hours"),
                "p90_wait_hours": None,
                "sla_compliance_pct": pb.get("peer_avg_sla_compliance_pct"),
                "overdue_rate_pct": None,
                "overdue_active_count": None,
                "perf_score": None,
                "confidence_fa": "میانگین گروه هم‌رده",
                "sla_coverage_pct": 100.0,
                "processes": items[0]["processes"],
                "org_post": pb.get("org_post"),
                "event_count": k["total_activities"],
            })
        else:
            items.append({
                "label": "میانگین هم‌رده‌ها (سرکوب‌شده برای حفظ حریم خصوصی)",
                "suppressed": True,
                "reason_fa": pb.get("reason_fa"),
                "processes": [],
                "event_count": 0,
                "sla_coverage_pct": 0.0,
            })
    elif scenario in ("persons", "offices", "deputies"):
        dim_field = "assg_norm" if scenario == "persons" else ("off_resolved" if scenario == "offices" else "dep_resolved")
        f_key = "person" if scenario == "persons" else ("office" if scenario == "offices" else "deputy")
        sel_targets = [norm_py_text(t) for t in (targets or []) if norm_py_text(t)]
        if not sel_targets:
            w0, p0, _ = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=False)
            top_t = warehouse.execute_query(
                f'SELECT {dim_field} AS t, COUNT(*) AS c FROM "{mv}" {w0} GROUP BY 1 ORDER BY c DESC LIMIT 4',
                p0,
                limit=4,
            )["rows"]
            sel_targets = [str(r["t"]) for r in top_t]
        for tname in sel_targets[:6]:
            items.append(_eval_slice(tname, {**f, f_key: tname}))
    else:
        # person_vs_office or office_vs_deputy
        if scenario == "person_vs_office":
            p_name = (targets or [None])[0] or f.get("person")
            ind = get_individual_dashboard(db, user, dataset_id=ds.id, filters={**f, "person": p_name} if p_name else f)
            off_name = ind["entity"]["office_name"]
            items.append(_eval_slice(f"فرد: {ind['entity']['person']}", {**f, "person": ind["entity"]["person"]}))
            if off_name:
                items.append(_eval_slice(f"میانگین دفتر: {off_name}", {k: v for k, v in f.items() if k != "person"} | {"office": off_name}))
        else:
            o_name = (targets or [None])[0] or f.get("office")
            off_d = get_office_dashboard(db, user, dataset_id=ds.id, filters={**f, "office": o_name} if o_name else f)
            dep_name = off_d["entity"]["deputy_name"]
            items.append(_eval_slice(f"دفتر: {off_d['entity']['office_name']}", {**f, "office": off_d["entity"]["office_name"]}))
            if dep_name and scope.can_view_deputy:
                items.append(_eval_slice(f"کل معاونت: {dep_name}", {k: v for k, v in f.items() if k != "office"} | {"deputy": dep_name}))

    comparability = evaluate_comparability([it for it in items if not it.get("suppressed")])
    return {
        "scenario": scenario,
        "items": items,
        "comparability": comparability,
        "metric_catalog": METRIC_CATALOG,
    }


# ---------------------------------------------------------------------------
# 10. Bottlenecks & Overdue Backlog (§11 & §1.5)
# ---------------------------------------------------------------------------
def get_bottlenecks_and_overdue(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
    bucket: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_bottlenecks:
        raise PermissionError("دسترسی تحلیل گلوگاه‌های عملکردی برای نقش شما فعال نیست.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    mv = meta["mv_table"]
    f = dict(filters or {})
    thr = cfg["thresholds"]
    cal_cfg = cfg["working_calendar"]

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    snap_now = datetime.now(timezone.utc)
    snap_iso = snap_now.isoformat()
    eff_dwell_expr, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)
    near_r = float(thr.get("near_sla_ratio", 0.80))
    sev_r = float(thr.get("severe_sla_ratio", 2.00))

    # Overdue buckets across ALL active (in_progress) rows
    bucket_case_sql = f"""
    CASE
        WHEN std_v IS NULL OR ({eff_dwell_expr}) IS NULL THEN 'no_valid_sla'
        WHEN ({eff_dwell_expr}) <= std_v * {near_r} THEN 'within_sla'
        WHEN ({eff_dwell_expr}) <= std_v THEN 'near_sla'
        WHEN ({eff_dwell_expr}) <= std_v * {sev_r} THEN 'breached_sla'
        ELSE 'severe_delay'
    END
    """
    extra_and = " AND " if where_sql else " WHERE "
    bucket_rows = warehouse.execute_query(
        f"""
        SELECT {bucket_case_sql} AS bucket_key, COUNT(*) AS count
        FROM "{mv}" {where_sql} {extra_and} st_b = 'in_progress'
        GROUP BY 1
        """,
        params,
        limit=10,
    )["rows"]
    bucket_map = {r["bucket_key"]: int(r["count"] or 0) for r in bucket_rows}

    # Step & Organizational Bottlenecks
    step_bn = warehouse.execute_query(
        f"""
        SELECT
            process_k AS process_name,
            step_k AS step_name,
            COUNT(*) AS activity_count,
            ROUND(AVG(wait_v), 2) AS avg_wait_hours,
            ROUND(MEDIAN(wait_v), 2) AS median_wait_hours,
            ROUND(QUANTILE_CONT(wait_v, 0.90), 2) AS p90_wait_hours,
            ROUND(AVG(std_v), 2) AS avg_sla_hours,
            ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_breach_pct,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            ROUND(SUM(wait_v), 2) AS total_wait_hours
        FROM "{mv}" {where_sql}
        GROUP BY 1, 2
        ORDER BY COALESCE(sla_breach_pct, 0) DESC, overdue_active_count DESC, avg_wait_hours DESC NULLS LAST
        LIMIT 50
        """,
        params,
        limit=50,
    )["rows"]

    office_bn: list[dict[str, Any]] = []
    if scope.role_level != "regular_user":
        office_bn = warehouse.execute_query(
            f"""
            SELECT
                off_resolved AS office_name,
                MAX(dep_resolved) AS deputy_name,
                COUNT(*) AS activity_count,
                ROUND(AVG(wait_v), 2) AS avg_wait_hours,
                ROUND(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL), 0), 1) AS sla_breach_pct,
                COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count
            FROM "{mv}" {where_sql}
            GROUP BY 1
            ORDER BY overdue_active_count DESC, COALESCE(sla_breach_pct, 0) DESC
            LIMIT 40
            """,
            params,
            limit=40,
        )["rows"]

    # Overdue prioritized cases table (paginated + dual calendar/working dwell calculation)
    p_size = max(5, min(int(page_size), 100))
    p_num = max(1, int(page))
    offset = (p_num - 1) * p_size

    b_cond = ""
    b_params = list(params)
    if bucket and bucket in ("within_sla", "near_sla", "breached_sla", "severe_delay", "no_valid_sla"):
        b_cond = f" AND ({bucket_case_sql}) = ?"
        b_params.append(bucket)

    cnt_r = warehouse.execute_query(
        f'SELECT COUNT(*) AS c FROM "{mv}" {where_sql} {extra_and} st_b = \'in_progress\'{b_cond}',
        b_params,
        limit=1,
    )["rows"][0]
    total_items = int(cnt_r.get("c") or 0)

    items_raw = warehouse.execute_query(
        f"""
        SELECT
            row_id,
            obj_k AS object_id,
            process_k AS process_name,
            step_k AS step_name,
            assg_norm AS assignee_name,
            post_norm AS org_post,
            off_resolved AS office_name,
            dep_resolved AS deputy_name,
            ent_ts,
            j_date_ent,
            wait_v AS recorded_wait_hours,
            std_v AS sla_hours,
            ROUND(({eff_dwell_expr}), 2) AS effective_delay_hours,
            ROUND(CASE WHEN std_v > 0 AND ({eff_dwell_expr}) IS NOT NULL THEN (({eff_dwell_expr}) / std_v) ELSE NULL END, 2) AS sla_ratio,
            {bucket_case_sql} AS bucket_key
        FROM "{mv}" {where_sql} {extra_and} st_b = 'in_progress'{b_cond}
        ORDER BY COALESCE(sla_ratio, 0) DESC, COALESCE(effective_delay_hours, 0) DESC
        LIMIT {p_size} OFFSET {offset}
        """,
        b_params,
        limit=p_size,
    )["rows"]

    bucket_labels_fa = {
        "within_sla": "در محدوده استاندارد",
        "near_sla": "نزدیک به پایان استاندارد",
        "breached_sla": "عبور کرده از استاندارد",
        "severe_delay": "تأخیر شدید (بحرانی)",
        "no_valid_sla": "فاقد استاندارد یا تاریخ معتبر",
    }

    items: list[dict[str, Any]] = []
    for it in items_raw:
        ent_dt = None
        if it.get("ent_ts"):
            try:
                ent_dt = datetime.fromisoformat(str(it["ent_ts"]).replace("Z", "+00:00"))
            except Exception:
                ent_dt = None
        cal_dwell = round(max(0.0, (snap_now - ent_dt).total_seconds() / 3600.0), 2) if ent_dt else None
        work_dwell = compute_working_hours_between(ent_dt, snap_now, cal_cfg) if ent_dt else None
        bkey = str(it.get("bucket_key") or "no_valid_sla")
        items.append({
            "row_id": it.get("row_id"),
            "object_id": it.get("object_id"),
            "process_name": it.get("process_name"),
            "step_name": it.get("step_name"),
            "assignee_name": "کارشناس" if scope.mask_individual_names else it.get("assignee_name"),
            "org_post": it.get("org_post"),
            "office_name": it.get("office_name"),
            "deputy_name": it.get("deputy_name"),
            "entered_at_jalali": it.get("j_date_ent"),
            "recorded_wait_hours": _r(it.get("recorded_wait_hours"), 2),
            "calendar_dwell_hours": cal_dwell,
            "working_dwell_hours": work_dwell,
            "sla_hours": _r(it.get("sla_hours"), 2),
            "sla_ratio": _r(it.get("sla_ratio"), 2),
            "bucket_key": bkey,
            "bucket_label_fa": bucket_labels_fa.get(bkey, bkey),
        })

    return {
        "snapshot_at": snap_iso,
        "working_calendar": cal_cfg,
        "buckets": [
            {"key": "within_sla", "label_fa": bucket_labels_fa["within_sla"], "count": bucket_map.get("within_sla", 0)},
            {"key": "near_sla", "label_fa": bucket_labels_fa["near_sla"], "count": bucket_map.get("near_sla", 0)},
            {"key": "breached_sla", "label_fa": bucket_labels_fa["breached_sla"], "count": bucket_map.get("breached_sla", 0)},
            {"key": "severe_delay", "label_fa": bucket_labels_fa["severe_delay"], "count": bucket_map.get("severe_delay", 0)},
            {"key": "no_valid_sla", "label_fa": bucket_labels_fa["no_valid_sla"], "count": bucket_map.get("no_valid_sla", 0)},
        ],
        "step_bottlenecks": step_bn,
        "office_bottlenecks": office_bn,
        "overdue_cases": {
            "items": items,
            "total": total_items,
            "page": p_num,
            "page_size": p_size,
        },
        "thresholds": {"near_sla_ratio": near_r, "severe_sla_ratio": sev_r},
    }


# ---------------------------------------------------------------------------
# 11. Smart Executive Report (§10)
# ---------------------------------------------------------------------------
def get_executive_report(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_executive:
        raise PermissionError("دسترسی گزارش هوشمند مدیریتی غیرفعال است.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    mv = meta["mv_table"]
    f = dict(filters or {})
    thr = cfg["thresholds"]

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    snap_iso = datetime.now(timezone.utc).isoformat()
    _, overdue_bool_expr = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)
    sev_r = float(thr.get("severe_sla_ratio", 2.00))
    eff_d, _ = _overdue_cond_sql(str(thr.get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)

    ov_r = warehouse.execute_query(
        f"""
        SELECT
            COUNT(*) AS activity_count,
            COUNT(DISTINCT process_case_key) AS unique_cases,
            COUNT(DISTINCT CASE WHEN case_status = 'finished' THEN process_case_key END) AS finished_cases,
            AVG(wait_v) AS avg_wait_hours,
            MEDIAN(wait_v) AS median_wait_hours,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS sla_eval_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS sla_ok_count,
            COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS sla_breach_count,
            COUNT(*) FILTER (WHERE {overdue_bool_expr}) AS overdue_active_count,
            COUNT(*) FILTER (WHERE st_b = 'in_progress' AND std_v IS NOT NULL AND ({eff_d}) > std_v * {sev_r}) AS severe_overdue_count,
            COUNT(*) FILTER (WHERE is_rework_event = 1) AS rework_events
        FROM "{mv}" {where_sql}
        """,
        params,
        limit=1,
    )["rows"][0]

    tot = int(ov_r.get("activity_count") or 0)
    uniq_c = int(ov_r.get("unique_cases") or 0)
    fin_c = int(ov_r.get("finished_cases") or 0)
    comp_pct = round((fin_c / uniq_c) * 100.0, 1) if uniq_c > 0 else None
    se = int(ov_r.get("sla_eval_count") or 0)
    sla_comp = round((int(ov_r.get("sla_ok_count") or 0) / se) * 100.0, 1) if se > 0 else None
    sla_br = round((int(ov_r.get("sla_breach_count") or 0) / se) * 100.0, 1) if se > 0 else None
    sla_cov = round((se / max(tot, 1)) * 100.0, 1) if tot > 0 else 0.0
    rew_pct = round((int(ov_r.get("rework_events") or 0) / tot) * 100.0, 1) if tot > 0 else None

    # Previous period delta
    prev_from, prev_to = _previous_period_bounds(mv, meta, scope, f, ctx)
    prev_sla = None
    delta_sla = None
    if prev_from and prev_to:
        pw, pp, _ = _build_query_where(
            meta, scope, f, apply_time_filter=True, override_date_from=prev_from, override_date_to=prev_to, enforce_requested_scope=False
        )
        pr = warehouse.execute_query(
            f'SELECT COUNT(*) AS c, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS se, COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v) AS ok FROM "{mv}" {pw}',
            pp,
            limit=1,
        )["rows"][0]
        if int(pr.get("c") or 0) >= int(thr.get("min_sample_events", 10)) and int(pr.get("se") or 0) > 0:
            prev_sla = round((int(pr["ok"]) / int(pr["se"])) * 100.0, 1)
            if sla_comp is not None:
                delta_sla = round(sla_comp - prev_sla, 1)

    overall_ctx = {
        "activity_count": tot,
        "total_activities": tot,
        "unique_cases": uniq_c,
        "finished_cases": fin_c,
        "completion_rate_pct": comp_pct,
        "avg_wait_hours": _r(ov_r.get("avg_wait_hours"), 2),
        "median_wait_hours": _r(ov_r.get("median_wait_hours"), 2),
        "sla_compliance_pct": sla_comp,
        "sla_breach_pct": sla_br,
        "sla_coverage_pct": sla_cov,
        "prev_sla_compliance_pct": prev_sla,
        "sla_compliance_delta_pct": delta_sla,
        "overdue_active_count": int(ov_r.get("overdue_active_count") or 0),
        "severe_overdue_count": int(ov_r.get("severe_overdue_count") or 0),
        "rework_rate_pct": rew_pct,
    }

    bn = get_bottlenecks_and_overdue(db, user, dataset_id=ds.id, filters=f, page=1, page_size=10)

    # Office imbalance summaries
    offices_summary: list[dict[str, Any]] = []
    if scope.role_level != "regular_user":
        st_rows = warehouse.execute_query(
            f'SELECT off_resolved, assg_norm, COUNT(*) AS cnt FROM "{mv}" {where_sql} GROUP BY 1, 2',
            params,
            limit=2000,
        )["rows"]
        by_off: dict[str, list[float]] = {}
        for sr in st_rows:
            if sr["assg_norm"] != "تخصیص‌نیافته":
                by_off.setdefault(sr["off_resolved"], []).append(float(sr["cnt"] or 0))
        for oname, vals in by_off.items():
            imb = compute_gini_and_imbalance(vals)
            offices_summary.append({
                "office_name": oname,
                "workload_imbalance_ratio": imb["max_to_median_ratio"],
                "workload_gini": imb["gini"],
            })

    dq = compute_perf_data_quality(mv, meta, where_sql, params, ctx["ts_col"])
    rules = [
        {"code": r.code, "title_fa": r.title_fa, "metric_key": r.metric_key, "operator": r.operator, "threshold_value": r.threshold_value, "severity": r.severity, "is_enabled": r.is_enabled}
        for r in db.query(PerfEvalAlertRule).filter(PerfEvalAlertRule.organization_id == user.organization_id).all()
    ]
    resolved_states = {
        st.signal_fingerprint: {"status": st.status, "note": st.note, "resolved_at": st.resolved_at.isoformat()}
        for st in db.query(PerfEvalAlertState).filter(PerfEvalAlertState.organization_id == user.organization_id).all()
    }

    signals = generate_smart_executive_signals(
        overall=overall_ctx,
        offices=offices_summary,
        steps=bn["step_bottlenecks"],
        dq=dq,
        alert_rules=rules,
        resolved_fingerprints=resolved_states,
        historical_attribution_limited=meta["historical_attribution_limited"],
    )

    return {
        "generated_at": snap_iso,
        "time_basis": ctx["time_basis"],
        "scope_level": scope.role_level,
        "overall_summary": overall_ctx,
        "signals": signals,
        "top_step_bottlenecks": bn["step_bottlenecks"][:5],
        "overdue_buckets": bn["buckets"],
        "data_quality": dq,
        "decision_support_disclaimer_fa": (
            "این گزارش به‌صورت قواعدمدار و استنباطی بر اساس ثبت‌های کارتابل تولید شده و صرفاً پشتیبان تصمیم مدیریتی است؛ "
            "نتایج نباید بدون بررسی انسانی مبنای تصمیمات اداری یا انضباطی قرار گیرد."
        ),
    }


# ---------------------------------------------------------------------------
# 12. Raw Record Drill-Down & Numerical Traceability (§16)
# ---------------------------------------------------------------------------
def get_drill_records(
    db: Session,
    user: User,
    *,
    dataset_id: Optional[str] = None,
    filters: Optional[dict[str, Any]] = None,
    metric_filter: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_view_raw:
        raise PermissionError("دسترسی غیرمجاز: مشاهده ریز رکوردهای خام نیازمند مجوز perf_eval:view_raw است.")

    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    meta = _ensure_perf_summary_table(db, user, ds, cfg)
    mv = meta["mv_table"]
    f = dict(filters or {})

    where_sql, params, ctx = _build_query_where(meta, scope, f, apply_time_filter=True, enforce_requested_scope=True)
    snap_iso = datetime.now(timezone.utc).isoformat()
    _, overdue_bool_expr = _overdue_cond_sql(str(cfg["thresholds"].get("overdue_dwell_policy", "max_wait_or_dwell")), snap_iso)

    extra = ""
    if metric_filter == "sla_breach":
        extra = "wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v"
    elif metric_filter == "sla_compliant":
        extra = "wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v <= std_v"
    elif metric_filter == "overdue_active":
        extra = overdue_bool_expr
    elif metric_filter == "rework":
        extra = "is_rework_event = 1"
    elif metric_filter == "finished":
        extra = "case_status = 'finished'"
    elif metric_filter == "in_progress":
        extra = "case_status = 'in_progress'"

    if extra:
        where_sql = f"{where_sql} AND {extra}" if where_sql else f" WHERE {extra}"

    p_size = max(5, min(int(page_size), 100))
    p_num = max(1, int(page))
    offset = (p_num - 1) * p_size

    total = int(warehouse.execute_query(f'SELECT COUNT(*) AS c FROM "{mv}" {where_sql}', params, limit=1)["rows"][0]["c"] or 0)
    rows = warehouse.execute_query(
        f"""
        SELECT
            row_id,
            obj_k AS object_id,
            process_k AS process_name,
            step_k AS step_name,
            act_type_norm AS activity_type,
            assg_norm AS assignee_name,
            post_norm AS org_post,
            off_resolved AS office_name,
            dep_resolved AS deputy_name,
            j_date_ent AS entered_at_jalali,
            j_date_ext AS exited_at_jalali,
            ROUND(wait_v, 2) AS wait_hours,
            ROUND(std_v, 2) AS sla_hours,
            st_b AS step_status,
            case_status,
            is_rework_event
        FROM "{mv}" {where_sql}
        ORDER BY COALESCE(ent_ts, evt_ts) DESC NULLS LAST, row_id DESC
        LIMIT {p_size} OFFSET {offset}
        """,
        params,
        limit=p_size,
    )["rows"]

    if scope.mask_individual_names:
        for r in rows:
            r["assignee_name"] = "محفوظ (ماسک‌شده)"

    return {
        "total": total,
        "page": p_num,
        "page_size": p_size,
        "time_basis": ctx["time_basis"],
        "metric_filter": metric_filter,
        "items": rows,
    }
