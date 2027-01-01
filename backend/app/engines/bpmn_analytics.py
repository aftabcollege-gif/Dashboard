"""DuckDB SQL-backed BPMN multi-process discovery, bottleneck aggregation, and cartable/edge/trace drill-down.

Executes directly inside DuckDB over 100% of matching rows (400k–1M+ rows in sub-second/low-second time)
using the unified semantic & KPI contract (`process_contract.py`), while preserving full tenant isolation,
RBAC, RLS, CLS column hiding, and dynamic data masking (including search-oracle prevention).
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.rls_cls import DataSecurityContext, apply_cls_and_masking, is_safe_column_ident
from app.core.validation import gregorian_to_jalali, normalize_digits
from app.engines.bottleneck_rules import load_active_bottleneck_rule, score_steps_with_rule
from app.engines.bpmn_manager import get_dataset_schematics_payload
from app.engines.process_contract import (
    DATA_DICTIONARY_VERSION,
    KPI_FORMULA_VERSION,
    _detect_jalali_flags,
    classify_status,
    compute_event_object_trace_analytics,
    norm_py_text,
    parse_persian_float,
    sql_norm_col,
    sql_numeric_expr,
    sql_status_bucket_expr,
    sql_timestamp_expr,
    suggest_canonical_mapping,
    unit_multiplier,
)
from app.engines.query_engine import build_visual_query_sql
from app.engines.warehouse import warehouse
from app.models.data import Dataset, DatasetField
from app.models.identity import User
from app.models.intelligence import BpmnLayoutConfig, ProcessDatasetMapping


def _enrich_cols_meta(db: Session, dataset_id: str, cols_meta: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ds_fields = db.query(DatasetField).filter(DatasetField.dataset_id == dataset_id).all()
    disp_map = {f.field_name: (f.display_name or f.field_name) for f in ds_fields}
    out: list[dict[str, Any]] = []
    for c in cols_meta:
        cname = c.get("column_name")
        if cname:
            out.append({**c, "display_name": c.get("display_name") or disp_map.get(cname, cname)})
    return out


def _norm_py_text(val: Any) -> str:
    return norm_py_text(val)


def _sql_norm_col(col_name: str) -> str:
    return sql_norm_col(col_name)


def _pending_case_expr(
    status_col: Optional[str],
    custom_finished: Optional[list[str]] = None,
    custom_in_progress: Optional[list[str]] = None,
) -> str:
    if not status_col:
        return "1"
    bucket = sql_status_bucket_expr(
        status_col,
        custom_finished=custom_finished,
        custom_in_progress=custom_in_progress,
    )
    return f"CASE WHEN {bucket} = 'in_progress' THEN 1 ELSE 0 END"


def _overdue_case_expr(wait_expr: str, sla_expr: Optional[str], status_col: Optional[str]) -> str:
    conds: list[str] = []
    if sla_expr:
        conds.append(f"({wait_expr} IS NOT NULL AND {sla_expr} IS NOT NULL AND {sla_expr} > 0 AND {wait_expr} > {sla_expr})")
    if status_col:
        s = f"LOWER(COALESCE(CAST(\"{status_col}\" AS VARCHAR), ''))"
        conds.append(f"({s} LIKE '%تاخیر%' OR {s} LIKE '%تأخیر%' OR {s} LIKE '%overdue%')")
    if not conds:
        return "0"
    return f"CASE WHEN ({' OR '.join(conds)}) THEN 1 ELSE 0 END"


def _saved_dataset_mapping_to_bpmn_cfg(db: Session, organization_id: str, dataset_id: str) -> dict[str, Any]:
    """Reads dataset-level ProcessDatasetMapping so Process Intelligence mappings seed dashboards cleanly."""
    saved = (
        db.query(ProcessDatasetMapping)
        .filter(
            ProcessDatasetMapping.organization_id == organization_id,
            ProcessDatasetMapping.dataset_id == dataset_id,
        )
        .first()
    )
    if not saved or not isinstance(saved.mapping_json, dict):
        return {}
    raw = dict(saved.mapping_json)
    role_to_cfg = {
        "process_name": "process_field",
        "activity": "step_field",
        "case_id": "request_id_field",
        "row_id": "row_id_field",
        "actor": "assignee_field",
        "org_post": "org_post_field",
        "department": "office_field",
        "deputy_name": "deputy_field",
        "start_time": "entered_at_field",
        "timestamp": "entered_at_field",
        "end_time": "exited_at_field",
        "wait_hours": "wait_field",
        "sla_hours": "standard_time_field",
        "status": "status_field",
    }
    out: dict[str, Any] = {}
    for rk, ck in role_to_cfg.items():
        if rk in raw:
            val = raw[rk]
            if ck not in out or val is not None:
                out[ck] = val
    for opt_k in ("wait_unit", "standard_unit", "display_unit", "finished_status_values", "pending_status_values"):
        if opt_k in raw:
            out[opt_k] = raw[opt_k]
    return out


def resolve_effective_bpmn_config(
    visual_spec: dict[str, Any],
    viz_config: dict[str, Any] | None,
    avail_cols: list[str],
    cols_meta: list[dict[str, Any]] | None = None,
    field_overrides: dict[str, Any] | None = None,
    dataset_mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    avail_set = set(avail_cols)
    cols_info = [{"name": c, "label": c} for c in avail_cols]
    if cols_meta:
        meta_map = {m.get("column_name"): m for m in cols_meta if m.get("column_name")}
        cols_info = [
            {"name": c, "label": str((meta_map.get(c) or {}).get("display_name") or c)}
            for c in avail_cols
        ]

    ds_bpmn = dict(dataset_mapping or {})
    viz_bpmn = dict((viz_config or {}).get("bpmn_config") or {})
    spec_bpmn = dict((visual_spec or {}).get("bpmn_config") or {})
    overrides = dict(field_overrides or {})

    # Track explicit clears ("", None, "__NONE__") from user-saved configs or live overrides so they NEVER snap back
    explicitly_cleared: set[str] = set()
    for src in (ds_bpmn, viz_bpmn, spec_bpmn, overrides):
        for k, v in src.items():
            if v in ("", None, "__NONE__"):
                explicitly_cleared.add(k)
            elif v:
                explicitly_cleared.discard(k)

    # Sync legacy/canonical aliases before suggestion
    pre_merged = {**ds_bpmn, **viz_bpmn, **spec_bpmn, **overrides}
    for k, v in list(pre_merged.items()):
        if v in ("", "__NONE__"):
            pre_merged[k] = None
    if not pre_merged.get("standard_time_field") and pre_merged.get("sla_field"):
        pre_merged["standard_time_field"] = pre_merged["sla_field"]
    if not pre_merged.get("sla_field") and pre_merged.get("standard_time_field"):
        pre_merged["sla_field"] = pre_merged["standard_time_field"]
    if not pre_merged.get("org_post_field") and pre_merged.get("assignee_role_field"):
        pre_merged["org_post_field"] = pre_merged["assignee_role_field"]
    if not pre_merged.get("assignee_role_field") and pre_merged.get("org_post_field"):
        pre_merged["assignee_role_field"] = pre_merged["org_post_field"]
    if not pre_merged.get("office_field") and pre_merged.get("department_field"):
        pre_merged["office_field"] = pre_merged["department_field"]
    if not pre_merged.get("department_field") and pre_merged.get("office_field"):
        pre_merged["department_field"] = pre_merged["office_field"]

    suggestion = suggest_canonical_mapping(
        cols_info,
        existing_mapping=pre_merged,
        user_confirmed=bool(pre_merged.get("user_confirmed")),
    )
    inferred = suggestion["mapping"]

    merged: dict[str, Any] = {**inferred, **ds_bpmn, **viz_bpmn, **spec_bpmn, **overrides}

    field_keys = (
        "process_field",
        "step_field",
        "step_id_field",
        "row_id_field",
        "request_id_field",
        "request_title_field",
        "entered_at_field",
        "exited_at_field",
        "wait_field",
        "sla_field",
        "standard_time_field",
        "status_field",
        "assignee_field",
        "assignee_role_field",
        "org_post_field",
        "office_field",
        "department_field",
        "deputy_field",
        "usage_date_col",
        "usage_month_col",
        "usage_year_col",
    )
    for fk in field_keys:
        val = merged.get(fk)
        if fk in explicitly_cleared and val in ("", None, "__NONE__"):
            merged[fk] = None
            continue
        if not val or val not in avail_set or not is_safe_column_ident(str(val)):
            if fk in explicitly_cleared or pre_merged.get("user_confirmed"):
                merged[fk] = None
            else:
                inf_val = inferred.get(fk)
                merged[fk] = inf_val if (inf_val and inf_val in avail_set) else None

    # Keep canonical & legacy aliases aligned after validation
    std_eff = merged.get("standard_time_field") or merged.get("sla_field")
    merged["standard_time_field"] = std_eff
    merged["sla_field"] = std_eff

    post_eff = merged.get("org_post_field") or merged.get("assignee_role_field")
    merged["org_post_field"] = post_eff
    merged["assignee_role_field"] = post_eff

    off_eff = merged.get("office_field") or merged.get("department_field")
    merged["office_field"] = off_eff
    merged["department_field"] = off_eff

    # Auto-heal legacy saved widgets where process_field or step_field collided with assignee_field (unless explicitly set)
    if not (field_overrides and field_overrides.get("assignee_field")) and "assignee_field" not in spec_bpmn:
        if merged.get("assignee_field") and merged.get("assignee_field") in (
            merged.get("process_field"),
            merged.get("step_field"),
        ):
            inf_assg = inferred.get("assignee_field")
            merged["assignee_field"] = inf_assg if (inf_assg and inf_assg in avail_set) else None

    if not merged.get("step_field") and "step_field" not in explicitly_cleared:
        xf = visual_spec.get("x_field") or visual_spec.get("dimension")
        if xf and xf in avail_set and is_safe_column_ident(str(xf)):
            merged["step_field"] = xf
        elif avail_cols:
            merged["step_field"] = avail_cols[0]

    if not merged.get("wait_field") and "wait_field" not in explicitly_cleared:
        yf = visual_spec.get("y_field") or visual_spec.get("measure")
        if yf and yf != "*" and yf in avail_set and is_safe_column_ident(str(yf)) and yf != merged.get("step_field"):
            merged["wait_field"] = yf

    merged.setdefault("wait_unit", "hours")
    merged.setdefault("standard_unit", merged.get("wait_unit") or "hours")
    merged.setdefault("display_unit", "hours")
    merged.setdefault("heatmap_enabled", True)
    merged.setdefault("heatmap_metric", "avg_wait" if merged.get("wait_field") else "pending_count")
    if merged.get("primary_display_level") not in ("processes_overview", "process_map"):
        merged["primary_display_level"] = "processes_overview"
    merged.setdefault("usage_mode", "date_column")
    merged.setdefault("usage_calendar", "auto")
    merged["mapping_diagnostics"] = {
        "version": suggestion["version"],
        "warnings": suggestion["warnings"],
        "conflicts": suggestion["conflicts"],
        "requires_confirmation": suggestion["requires_confirmation"],
        "is_confirmed": bool(pre_merged.get("user_confirmed") or suggestion["is_confirmed"]),
    }
    return merged


def validate_bpmn_mapping_for_widget(
    avail_cols: list[str],
    cols_meta: list[dict[str, Any]],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Validates column existence, CLS visibility, and semantic data-type compatibility for BPMN widget mappings."""
    avail_set = set(avail_cols)
    type_map = {str(m.get("column_name")): str(m.get("column_type") or "").upper() for m in cols_meta if m.get("column_name")}

    role_labels = {
        "process_field": "ستون نام فرآیند",
        "step_field": "ستون نام گام",
        "request_id_field": "ستون شناسه پرونده / شیء",
        "row_id_field": "ستون ترتیب رویداد / ردیف",
        "entered_at_field": "ستون تاریخ / زمان ورود",
        "exited_at_field": "ستون تاریخ / زمان خروج",
        "wait_field": "ستون مدت انتظار واقعی",
        "standard_time_field": "ستون زمان استاندارد / SLA",
        "sla_field": "ستون زمان استاندارد / SLA",
        "status_field": "ستون وضعیت",
        "assignee_field": "ستون اقدام‌کننده / کارشناس",
        "org_post_field": "ستون سمت / پست سازمانی",
        "office_field": "ستون دفتر / واحد سازمانی",
        "deputy_field": "ستون معاونت",
        "usage_date_col": "ستون تاریخ نمودار ماهانه",
        "usage_month_col": "ستون ماه نمودار ماهانه",
        "usage_year_col": "ستون سال نمودار ماهانه",
    }

    cleaned: dict[str, Any] = {}
    for rk, val in candidate.items():
        if rk in role_labels:
            if val in (None, "", "__NONE__"):
                cleaned[rk] = None
            else:
                sval = str(val).strip()
                if sval not in avail_set or not is_safe_column_ident(sval):
                    raise ValueError(f"ستون انتخاب‌شده «{sval}» برای «{role_labels[rk]}» در منبع داده موجود یا قابل دسترس نیست.")
                ctype = type_map.get(sval, "")
                if rk in ("wait_field", "standard_time_field", "sla_field"):
                    if any(bt in ctype for bt in ("BOOL", "DATE", "TIMESTAMP", "BLOB")):
                        raise ValueError(
                            f"ستون «{sval}» (نوع {ctype}) با فیلد عددی «{role_labels[rk]}» سازگار نیست؛ لطفاً ستون عددی انتخاب کنید."
                        )
                if rk in ("entered_at_field", "exited_at_field", "usage_date_col"):
                    if any(nt in ctype for nt in ("BOOL", "DOUBLE", "FLOAT", "DECIMAL")):
                        raise ValueError(
                            f"ستون «{sval}» (نوع {ctype}) برای «{role_labels[rk]}» معتبر نیست؛ ستون تاریخ یا متن تاریخ‌دار انتخاب کنید."
                        )
                cleaned[rk] = sval
        else:
            cleaned[rk] = val

    if not cleaned.get("step_field"):
        raise ValueError("انتخاب «ستون نام گام» الزامی است و نمی‌تواند خالی باشد.")
    if cleaned.get("process_field") and cleaned.get("step_field") == cleaned.get("process_field"):
        raise ValueError("ستون «نام فرآیند» و «نام گام» نمی‌توانند یکسان باشند.")
    if cleaned.get("request_id_field") and cleaned.get("step_field") == cleaned.get("request_id_field"):
        raise ValueError("ستون «نام گام» و «شناسه پرونده» نمی‌توانند یکسان باشند.")

    # Align aliases cleanly
    if "standard_time_field" in cleaned or "sla_field" in cleaned:
        std_v = cleaned.get("standard_time_field") if "standard_time_field" in cleaned else cleaned.get("sla_field")
        cleaned["standard_time_field"] = std_v
        cleaned["sla_field"] = std_v
    if "org_post_field" in cleaned or "assignee_role_field" in cleaned:
        pv = cleaned.get("org_post_field") if "org_post_field" in cleaned else cleaned.get("assignee_role_field")
        cleaned["org_post_field"] = pv
        cleaned["assignee_role_field"] = pv
    if "office_field" in cleaned or "department_field" in cleaned:
        ov = cleaned.get("office_field") if "office_field" in cleaned else cleaned.get("department_field")
        cleaned["office_field"] = ov
        cleaned["department_field"] = ov

    return cleaned


def _build_process_filtered_ctes(
    base_ctes: str,
    base_params: list[Any],
    proc_col: Optional[str],
    active_process: Optional[str],
) -> tuple[str, list[Any]]:
    params = list(base_params)
    if proc_col and active_process:
        norm_p = _norm_py_text(active_process)
        proc_col_sql = _sql_norm_col(proc_col)
        proc_cte = (
            f"{base_ctes}, "
            f"_proc_base AS (SELECT * FROM _base WHERE {proc_col_sql} = ?)"
        )
        params.append(norm_p)
        return proc_cte, params
    return f"{base_ctes}, _proc_base AS (SELECT * FROM _base)", params


def _safe_float(v: Any, digits: int = 1, default: Optional[float] = 0.0) -> Optional[float]:
    parsed = parse_persian_float(v)
    if parsed is None:
        return default
    return round(parsed, digits)


def _safe_int(v: Any, default: int = 0) -> int:
    try:
        if v is None:
            return default
        return int(v)
    except Exception:
        return default


def _sanitize_cfg_for_cls(cfg: dict[str, Any], denied: set[str]) -> dict[str, Any]:
    """Removes CLS-denied column names from returned config & analytics inputs."""
    if not denied:
        return cfg
    out = dict(cfg)
    for k, v in list(out.items()):
        if isinstance(v, str) and v in denied:
            out[k] = None
    return out


def execute_bpmn_widget_sql(
    db: Session,
    ds: Dataset,
    visual_spec: dict[str, Any],
    viz_config: dict[str, Any] | None,
    filters: list[dict[str, Any]],
    rls_clauses: list[str],
    rls_params: list[Any],
    *,
    user: Optional[User] = None,
    public_mode: bool = False,
    enforce_join_rbac: bool = True,
    process_name_override: Optional[str] = None,
    field_overrides: dict[str, Any] | None = None,
    raw_row_threshold: int = 1500,
    widget_id: Optional[str] = None,
) -> dict[str, Any]:
    """Executes SQL BPMN multi-process summary + unified contract KPIs + 6-category bottlenecks + transitions + cartable assignees."""
    t0 = time.perf_counter()
    sec_bundle: dict[str, Any] = {}
    sql_raw, _, _ = build_visual_query_sql(
        db,
        ds,
        visual_spec,
        filters,
        rls_clauses,
        rls_params,
        raw_mode=True,
        user=user,
        public_mode=public_mode,
        enforce_join_rbac=enforce_join_rbac,
        security_bundle_out=sec_bundle,
    )
    base_ctes: str = sec_bundle["base_ctes"]
    base_params: list[Any] = sec_bundle["base_params"]
    avail_cols: list[str] = sec_bundle.get("avail_cols") or []
    cols_meta: list[dict[str, Any]] = _enrich_cols_meta(db, ds.id, sec_bundle.get("cols_meta") or [])
    eff_ctx: DataSecurityContext = sec_bundle.get("merged_sec_ctx") or DataSecurityContext(
        "system", [], [], set(), {}, "legacy"
    )
    denied_cols = set(eff_ctx.hidden_columns or set())

    ds_mapping = _saved_dataset_mapping_to_bpmn_cfg(db, ds.organization_id, ds.id)
    raw_cfg = resolve_effective_bpmn_config(
        visual_spec, viz_config, avail_cols, cols_meta, field_overrides, dataset_mapping=ds_mapping
    )
    cfg = _sanitize_cfg_for_cls(raw_cfg, denied_cols)

    schematics = get_dataset_schematics_payload(
        db,
        organization_id=ds.organization_id,
        dataset_id=ds.id,
    )
    schem_by_norm_name: dict[str, dict[str, Any]] = {}
    for sch in schematics:
        for nm in (sch.get("source_process_name"), sch.get("name")):
            k = _norm_py_text(nm)
            if k and k not in schem_by_norm_name:
                schem_by_norm_name[k] = sch

    proc_col: Optional[str] = cfg.get("process_field")
    step_col: Optional[str] = cfg.get("step_field")
    wait_col: Optional[str] = cfg.get("wait_field")
    sla_col: Optional[str] = cfg.get("standard_time_field") or cfg.get("sla_field")
    assignee_col: Optional[str] = cfg.get("assignee_field")
    role_col: Optional[str] = cfg.get("org_post_field") or cfg.get("assignee_role_field")
    req_col: Optional[str] = cfg.get("request_id_field")
    status_col: Optional[str] = cfg.get("status_field")

    wait_unit = str(cfg.get("wait_unit") or "hours")
    std_unit = str(cfg.get("standard_unit") or wait_unit or "hours")
    disp_unit = str(cfg.get("display_unit") or "hours")
    w_mult = unit_multiplier(wait_unit, disp_unit)
    s_mult = unit_multiplier(std_unit, disp_unit)

    col_t_map = {str(m.get("column_name")): str(m.get("column_type") or "") for m in cols_meta if m.get("column_name")}
    wait_expr = f"({sql_numeric_expr(wait_col, col_t_map.get(wait_col))} * {w_mult})" if wait_col else "NULL::DOUBLE"
    sla_expr = f"({sql_numeric_expr(sla_col, col_t_map.get(sla_col))} * {s_mult})" if sla_col else "NULL::DOUBLE"
    pending_expr = _pending_case_expr(status_col, cfg.get("finished_status_values"), cfg.get("pending_status_values"))
    overdue_expr = _overdue_case_expr(wait_expr, sla_expr if sla_col else None, status_col)

    # 1) Exact total matching rows across entire dataset (e.g., 400,000+ rows)
    total_cnt_res = warehouse.execute_query(
        f"WITH {base_ctes} SELECT COUNT(*) AS total_rows FROM _base",
        base_params,
    )
    total_source_rows = _safe_int(total_cnt_res["rows"][0]["total_rows"]) if total_cnt_res["rows"] else 0

    # 2) Multi-process discovery & step preview aggregation over 100% of rows
    processes: list[dict[str, Any]] = []
    obj_count_sql = (
        f"COUNT(DISTINCT NULLIF(TRIM(CAST(\"{req_col}\" AS VARCHAR)), ''))"
        if (req_col and req_col not in denied_cols)
        else "0"
    )
    if proc_col and step_col:
        norm_proc_col_sql = _sql_norm_col(proc_col)
        norm_step_col_sql = _sql_norm_col(step_col)
        proc_sql = (
            f"WITH {base_ctes} "
            f"SELECT {norm_proc_col_sql} AS process_name, "
            f"COUNT(*) AS total_count, "
            f"{obj_count_sql} AS object_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
            f"COUNT(DISTINCT {norm_step_col_sql}) AS step_count, "
            f"ROUND(AVG({wait_expr}), 1) AS avg_wait_hours, "
            f"SUM({overdue_expr}) AS overdue_count, "
            f"COUNT(*) FILTER (WHERE {wait_expr} IS NOT NULL AND {sla_expr} > 0) AS sla_eval_count "
            f"FROM _base "
            f"WHERE {norm_proc_col_sql} != '' "
            f"GROUP BY 1 "
            f"ORDER BY total_count DESC "
            f"LIMIT 200"
        )
        proc_res = warehouse.execute_query(proc_sql, base_params)

        # Single fast GROUP BY (process_name, step_name) for Level 1 tooltips & bottleneck counts
        proc_step_sql = (
            f"WITH {base_ctes} "
            f"SELECT {norm_proc_col_sql} AS process_name, "
            f"{norm_step_col_sql} AS step_name, "
            f"COUNT(*) AS total_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
            f"ROUND(AVG({wait_expr}), 1) AS avg_wait_hours, "
            f"SUM({overdue_expr}) AS overdue_count "
            f"FROM _base "
            f"WHERE {norm_proc_col_sql} != '' AND {norm_step_col_sql} != '' "
            f"GROUP BY 1, 2 "
            f"ORDER BY 1 ASC, total_count DESC "
            f"LIMIT 2500"
        )
        ps_res = warehouse.execute_query(proc_step_sql, base_params)
        steps_by_proc: dict[str, list[dict[str, Any]]] = {}
        for sr in ps_res["rows"]:
            pn = str(sr.get("process_name") or "").strip()
            sn = str(sr.get("step_name") or "").strip()
            if pn and sn:
                steps_by_proc.setdefault(pn, []).append(
                    {
                        "step_name": sn,
                        "total_count": _safe_int(sr.get("total_count")),
                        "pending_count": _safe_int(sr.get("pending_count")),
                        "completed_count": _safe_int(sr.get("completed_count")),
                        "avg_wait_hours": _safe_float(sr.get("avg_wait_hours"), default=0.0) or 0.0,
                        "overdue_count": _safe_int(sr.get("overdue_count")),
                    }
                )

        for pr in proc_res["rows"]:
            pname = str(pr.get("process_name") or "").strip()
            if not pname:
                continue
            sch = schem_by_norm_name.get(_norm_py_text(pname))
            act_desc_map: dict[str, str] = {}
            if sch:
                for act in sch.get("activities") or []:
                    dtxt = str(act.get("description") or "").strip()
                    if dtxt:
                        for key_n in (act.get("mapped_data_step"), act.get("name")):
                            if key_n:
                                act_desc_map[_norm_py_text(key_n)] = dtxt
            p_avg_w = _safe_float(pr.get("avg_wait_hours"), default=0.0) or 0.0
            raw_steps = steps_by_proc.get(pname, [])
            b_cnt = 0
            enriched_steps: list[dict[str, Any]] = []
            for st in raw_steps:
                is_bn = bool(st["overdue_count"] > 0 or (p_avg_w > 0 and st["avg_wait_hours"] > p_avg_w * 1.35))
                if is_bn:
                    b_cnt += 1
                enriched_steps.append(
                    {
                        **st,
                        "description": act_desc_map.get(_norm_py_text(st["step_name"]), ""),
                        "is_bottleneck": is_bn,
                    }
                )
            s_eval = _safe_int(pr.get("sla_eval_count"))
            o_cnt = _safe_int(pr.get("overdue_count"))
            processes.append(
                {
                    "process_name": pname,
                    "process_id": sch.get("process_id") if sch else None,
                    "description": (sch.get("description") if sch else "") or "",
                    "has_schematic": bool(sch),
                    "schematic_mode": sch.get("schematic_mode") if sch else None,
                    "total_count": _safe_int(pr.get("total_count")),
                    "object_count": _safe_int(pr.get("object_count")),
                    "pending_count": _safe_int(pr.get("pending_count")),
                    "completed_count": _safe_int(pr.get("completed_count")),
                    "step_count": _safe_int(pr.get("step_count")),
                    "avg_wait_hours": p_avg_w,
                    "overdue_count": o_cnt,
                    "sla_breach_pct": round((o_cnt / s_eval) * 100.0, 1) if s_eval > 0 else None,
                    "bottleneck_count": b_cnt,
                    "steps_preview": enriched_steps[:20],
                }
            )
    elif step_col and total_source_rows > 0:
        # Single-process fallback so Level 1 Overview stays rich even without process_field
        norm_step_col_sql = _sql_norm_col(step_col)
        single_res = warehouse.execute_query(
            f"WITH {base_ctes} "
            f"SELECT COUNT(*) AS total_count, "
            f"{obj_count_sql} AS object_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
            f"COUNT(DISTINCT {norm_step_col_sql}) AS step_count, "
            f"ROUND(AVG({wait_expr}), 1) AS avg_wait_hours, "
            f"SUM({overdue_expr}) AS overdue_count, "
            f"COUNT(*) FILTER (WHERE {wait_expr} IS NOT NULL AND {sla_expr} > 0) AS sla_eval_count "
            f"FROM _base",
            base_params,
        )
        pr = single_res["rows"][0] if single_res["rows"] else {}
        sch = schematics[0] if schematics else None
        pname = (sch.get("source_process_name") or sch.get("name")) if sch else ds.name
        s_eval = _safe_int(pr.get("sla_eval_count"))
        o_cnt = _safe_int(pr.get("overdue_count"))
        processes.append(
            {
                "process_name": pname,
                "process_id": sch.get("process_id") if sch else None,
                "description": (sch.get("description") if sch else "") or "",
                "has_schematic": bool(sch),
                "schematic_mode": sch.get("schematic_mode") if sch else None,
                "total_count": _safe_int(pr.get("total_count")),
                "object_count": _safe_int(pr.get("object_count")),
                "pending_count": _safe_int(pr.get("pending_count")),
                "completed_count": _safe_int(pr.get("completed_count")),
                "step_count": _safe_int(pr.get("step_count")),
                "avg_wait_hours": _safe_float(pr.get("avg_wait_hours"), default=0.0) or 0.0,
                "overdue_count": o_cnt,
                "sla_breach_pct": round((o_cnt / s_eval) * 100.0, 1) if s_eval > 0 else None,
                "bottleneck_count": 0,
                "steps_preview": [],
            }
        )

    # Determine active process scope:
    has_active_proc_filter = bool(
        proc_col
        and any(
            flt.get("is_active", True) and str(flt.get("field_name") or flt.get("field") or "") == proc_col
            for flt in (filters or [])
        )
    )
    active_process: Optional[str] = None
    if process_name_override == "__ALL__":
        active_process = None
    elif process_name_override:
        active_process = _norm_py_text(process_name_override)
    elif len(processes) == 1:
        active_process = processes[0]["process_name"]
    elif len(processes) > 1 and (total_source_rows > raw_row_threshold or has_active_proc_filter):
        active_process = processes[0]["process_name"]

    proc_ctes, proc_params = _build_process_filtered_ctes(base_ctes, base_params, proc_col, active_process)

    # 3) Active row count (inside selected process)
    active_cnt_res = warehouse.execute_query(
        f"WITH {proc_ctes} SELECT COUNT(*) AS cnt FROM _proc_base",
        proc_params,
    )
    active_source_rows = _safe_int(active_cnt_res["rows"][0]["cnt"]) if active_cnt_res["rows"] else 0

    step_summary: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    assignees_by_step: dict[str, list[dict[str, Any]]] = {}
    contract_analytics: dict[str, Any] = {}

    if step_col and active_source_rows > 0:
        contract_analytics = compute_event_object_trace_analytics(
            proc_ctes,
            proc_params,
            cfg,
            active_process=active_process,
            eff_ctx=eff_ctx,
            wait_unit=wait_unit,
            standard_unit=std_unit,
            display_unit=disp_unit,
            step_limit=120,
            cols_meta=cols_meta,
        )
        for idx, sm in enumerate(contract_analytics.get("step_metrics") or []):
            sname = str(sm.get("step_name") or "").strip()
            if not sname:
                continue
            std_avg = sm.get("standard_avg")
            breach_pct = sm.get("out_of_standard_pct")
            step_summary.append(
                {
                    "step_name": sname,
                    "step_order": idx + 1,
                    "total_count": _safe_int(sm.get("event_count")),
                    "event_count": _safe_int(sm.get("event_count")),
                    "object_count": _safe_int((sm.get("object_metrics") or {}).get("object_count") or sm.get("distinct_objects")),
                    "pending_count": _safe_int(sm.get("in_progress_events_count")),
                    "completed_count": _safe_int(sm.get("finished_events_count")),
                    "unknown_status_count": _safe_int(sm.get("unknown_status_events_count")),
                    "avg_wait_hours": sm.get("avg_wait") if sm.get("avg_wait") is not None else 0.0,
                    "median_wait_hours": sm.get("median_wait"),
                    "p90_wait_hours": sm.get("p90_wait"),
                    "p95_wait_hours": sm.get("p95_wait"),
                    "min_wait_hours": sm.get("min_wait") if sm.get("min_wait") is not None else 0.0,
                    "max_wait_hours": sm.get("max_wait") if sm.get("max_wait") is not None else 0.0,
                    "sum_wait_hours": sm.get("sum_wait"),
                    # Strict nullable standard time: NEVER default missing SLA to 24.0!
                    "sla_hours": round(float(std_avg), 2) if std_avg is not None else None,
                    "sla_source": "dataset_column" if std_avg is not None else "unconfigured",
                    "overdue_count": _safe_int(sm.get("out_of_standard_count")),
                    "sla_breach_pct": round(float(breach_pct), 1) if breach_pct is not None else None,
                    "deviation_from_standard": sm.get("deviation_from_standard"),
                    "deviation_pct": sm.get("deviation_pct"),
                    "rework_count": _safe_int(sm.get("rework_events_count")),
                    "revisit_objects_count": _safe_int(sm.get("revisit_objects_count")),
                    "rework_rate": float(sm.get("rework_rate_pct") or 0.0),
                    "extra_rework_wait": sm.get("extra_rework_wait"),
                    "backtrack_inflow_count": _safe_int(sm.get("backtrack_inflow_count")),
                    "backtrack_outflow_count": _safe_int(sm.get("backtrack_outflow_count")),
                    "assignee_count": _safe_int(sm.get("assignee_count")),
                    "episodic_spike_ratio": float(sm.get("episodic_spike_ratio") or 1.0),
                    "top_assignee_share": float(sm.get("top_assignee_share") or 0.0),
                    "assignee_wait_dispersion": float(sm.get("assignee_wait_dispersion") or 1.0),
                    "object_metrics": sm.get("object_metrics"),
                    "raw_metrics": sm.get("raw_metrics"),
                }
            )

        for tr in (contract_analytics.get("transitions") or []):
            transitions.append(
                {
                    "source": tr["from_step"],
                    "target": tr["to_step"],
                    "from_step": tr["from_step"],
                    "to_step": tr["to_step"],
                    "flow_count": _safe_int(tr.get("count")),
                    "distinct_objects": _safe_int(tr.get("distinct_objects")),
                    "share_pct": tr.get("share_pct"),
                    "transition_type": tr.get("transition_type"),
                    "is_self_loop": bool(tr.get("is_self_loop")),
                    "is_backward": bool(tr.get("is_backward")),
                    "backward_count": _safe_int(tr.get("backward_count")),
                    "revisit_count": _safe_int(tr.get("revisit_count")),
                    "avg_wait_hours": tr.get("avg_wait_hours"),
                    "sum_wait_hours": tr.get("sum_wait_hours"),
                }
            )

        if not transitions and len(step_summary) >= 2:
            seq_counts = [min(step_summary[i]["total_count"], step_summary[i + 1]["total_count"]) for i in range(len(step_summary) - 1)]
            tot_seq = sum(seq_counts) or 1
            for i in range(len(step_summary) - 1):
                fc = seq_counts[i]
                transitions.append(
                    {
                        "source": step_summary[i]["step_name"],
                        "target": step_summary[i + 1]["step_name"],
                        "from_step": step_summary[i]["step_name"],
                        "to_step": step_summary[i + 1]["step_name"],
                        "flow_count": fc,
                        "distinct_objects": 0,
                        "share_pct": round((fc / tot_seq) * 100.0, 2),
                        "transition_type": "normal",
                        "is_self_loop": False,
                        "is_backward": False,
                    }
                )

        # 5) Top cartable assignees per step across 100% of rows (strictly CLS-checked!)
        if assignee_col and assignee_col not in denied_cols:
            norm_step_sql = _sql_norm_col(step_col)
            role_safe = role_col if (role_col and role_col not in denied_cols) else None
            # Keep exact column names so apply_cls_and_masking masks BOTH assignee_col and role_col!
            role_proj = f', CAST("{role_safe}" AS VARCHAR) AS "{role_safe}"' if role_safe else ""
            role_sel_col = f', "{role_safe}"' if role_safe else ""
            role_grp = ", 3" if role_safe else ""
            raw_assg_sql = (
                f"WITH {proc_ctes}, "
                f"_assg AS ("
                f"  SELECT {norm_step_sql} AS step_name, "
                f'  CAST("{assignee_col}" AS VARCHAR) AS "{assignee_col}"'
                f"  {role_proj}, "
                f"  {wait_expr} AS wait_val, "
                f"  {pending_expr} AS is_pending, "
                f"  {overdue_expr} AS is_overdue "
                f"  FROM _proc_base WHERE {norm_step_sql} != ''"
                f") "
                f'SELECT step_name, "{assignee_col}"{role_sel_col}, '
                f"COUNT(*) AS total_count, "
                f"SUM(is_pending) AS pending_count, "
                f"ROUND(COALESCE(AVG(CASE WHEN is_pending = 1 THEN wait_val END), AVG(wait_val), 0), 1) AS avg_wait_hours, "
                f"ROUND(COALESCE(MAX(CASE WHEN is_pending = 1 THEN wait_val END), MAX(wait_val), 0), 1) AS max_wait_hours, "
                f"SUM(CASE WHEN is_pending = 1 AND is_overdue = 1 THEN 1 ELSE 0 END) AS overdue_count "
                f"FROM _assg "
                f"GROUP BY 1, 2{role_grp} "
                f"ORDER BY step_name ASC, pending_count DESC, avg_wait_hours DESC "
                f"LIMIT 2000"
            )
            assg_res = warehouse.execute_query(raw_assg_sql, proc_params)
            vis_assg_cols, masked_assg_rows = apply_cls_and_masking(assg_res["columns"], assg_res["rows"], eff_ctx)
            for ar in masked_assg_rows:
                sname = str(ar.get("step_name") or "").strip()
                if not sname:
                    continue
                aname = str(ar.get(assignee_col) or "").strip() or "تخصیص‌نیافته"
                arole = str(ar.get(role_safe) or "").strip() if (role_safe and role_safe in vis_assg_cols) else ""
                bucket = assignees_by_step.setdefault(sname, [])
                if len(bucket) < 50:
                    bucket.append(
                        {
                            "assigneeName": aname,
                            "assigneeRole": arole,
                            "pendingCount": _safe_int(ar.get("pending_count")),
                            "totalCount": _safe_int(ar.get("total_count")),
                            "avgWaitHours": _safe_float(ar.get("avg_wait_hours"), default=0.0) or 0.0,
                            "maxWaitHours": _safe_float(ar.get("max_wait_hours"), default=0.0) or 0.0,
                            "overdueCount": _safe_int(ar.get("overdue_count")),
                        }
                    )

    active_rule = load_active_bottleneck_rule(
        db,
        organization_id=ds.organization_id,
        dataset_id=ds.id,
        process_name=active_process,
    )
    score_steps_with_rule(step_summary, rule=active_rule)

    saved_layout = None
    candidate_keys = [
        f"ds:{ds.id}|w:{widget_id or '*'}|p:{active_process or '*'}",
        f"ds:{ds.id}|w:{widget_id or '*'}|p:*",
        f"ds:{ds.id}|w:*|p:{active_process or '*'}",
        f"ds:{ds.id}|w:*|p:*",
    ]
    layout_rows = (
        db.query(BpmnLayoutConfig)
        .filter(
            BpmnLayoutConfig.organization_id == ds.organization_id,
            BpmnLayoutConfig.scope_key.in_(candidate_keys),
        )
        .all()
    )
    by_key = {lr.scope_key: lr for lr in layout_rows}
    for ck in candidate_keys:
        if ck in by_key:
            lr = by_key[ck]
            disp = lr.display_config_json or {}
            saved_layout = {
                "id": lr.id,
                "node_positions": lr.node_positions_json or {},
                "zoom": disp.get("zoom", 1.0),
                "pan_x": disp.get("pan_x", 0.0),
                "pan_y": disp.get("pan_y", 0.0),
            }
            break

    # 6) Fetch raw rows: full rows for small datasets (<= raw_row_threshold), representative 500 sample for huge datasets
    raw_limit = raw_row_threshold if active_source_rows <= raw_row_threshold else 500
    raw_rows_res = warehouse.execute_query(
        f"WITH {proc_ctes} SELECT * FROM _proc_base LIMIT {raw_limit}",
        proc_params,
    )
    vis_cols, masked_rows = apply_cls_and_masking(raw_rows_res["columns"], raw_rows_res["rows"], eff_ctx)

    exec_ms = round((time.perf_counter() - t0) * 1000, 3)
    mode = "raw_plus_sql" if active_source_rows <= raw_row_threshold else "sql_aggregated"

    # When single-process dataset has no process_field, enrich its synthetic steps_preview & bottleneck_count now
    if not proc_col and processes and step_summary:
        b_cnt = sum(1 for st in step_summary if str(st.get("bottleneck_level") or "") in ("critical", "warning"))
        processes[0]["bottleneck_count"] = b_cnt
        processes[0]["steps_preview"] = [
            {
                "step_name": st["step_name"],
                "total_count": st["total_count"],
                "pending_count": st["pending_count"],
                "completed_count": st["completed_count"],
                "avg_wait_hours": st["avg_wait_hours"],
                "overdue_count": st["overdue_count"],
                "description": "",
                "is_bottleneck": str(st.get("bottleneck_level") or "") in ("critical", "warning"),
            }
            for st in step_summary[:20]
        ]

    available_columns_meta = [
        {
            "name": c,
            "label": str(next((m.get("display_name") for m in cols_meta if m.get("column_name") == c), c)),
            "type": str(col_t_map.get(c, "")),
            "field_name": c,
            "display_name": str(next((m.get("display_name") for m in cols_meta if m.get("column_name") == c), c)),
            "data_type": str(col_t_map.get(c, "")),
        }
        for c in vis_cols
    ]

    return {
        "columns": vis_cols,
        "rows": masked_rows,
        "row_count": len(masked_rows),
        "execution_ms": exec_ms,
        "cache_hit": False,
        "data_version": ds.data_version,
        "generated_sql": sql_raw,
        "bpmn_analytics": {
            "data_dictionary_version": DATA_DICTIONARY_VERSION,
            "kpi_formula_version": KPI_FORMULA_VERSION,
            "mode": mode,
            "primary_display_level": cfg.get("primary_display_level", "processes_overview"),
            "total_source_rows": total_source_rows,
            "active_source_rows": active_source_rows,
            "sampled_raw_rows": len(masked_rows),
            "processes": processes,
            "active_process": active_process,
            "schematics": schematics,
            "mapping": cfg,
            "available_columns": vis_cols,
            "available_columns_meta": available_columns_meta,
            "step_summary": step_summary,
            "transitions": transitions,
            "assignees_by_step": assignees_by_step,
            "overall_metrics": contract_analytics.get("overall_metrics") or {},
            "ordering_report": contract_analytics.get("ordering_report") or {},
            "data_quality": contract_analytics.get("data_quality") or {},
            "rework_intelligence": contract_analytics.get("rework_intelligence") or {},
            "conditional_paths": contract_analytics.get("conditional_paths") or {"variants": [], "branch_comparisons": []},
            "organizational_analytics": contract_analytics.get("organizational_analytics") or {},
            "saved_layout": saved_layout,
            "active_rule": (
                {
                    "id": active_rule.id,
                    "name": active_rule.name,
                    "formula_json": active_rule.metric_weights_json,
                    "threshold_score": active_rule.warning_threshold,
                    "critical_threshold": active_rule.critical_threshold,
                    "formula_expression": active_rule.formula_expression,
                    "severity": "critical" if active_rule.critical_threshold <= 55 else "high",
                }
                if active_rule
                else None
            ),
        },
    }


def execute_bpmn_step_drill(
    db: Session,
    ds: Dataset,
    visual_spec: dict[str, Any],
    viz_config: dict[str, Any] | None,
    filters: list[dict[str, Any]],
    rls_clauses: list[str],
    rls_params: list[Any],
    *,
    step_name: Optional[str] = None,
    from_step: Optional[str] = None,
    to_step: Optional[str] = None,
    object_id: Optional[str] = None,
    process_name: Optional[str] = None,
    assignee_name: Optional[str] = None,
    pending_only: bool = False,
    sla_status: Optional[str] = None,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    field_overrides: dict[str, Any] | None = None,
    usage_mode: Optional[str] = None,
    usage_date_col: Optional[str] = None,
    usage_month_col: Optional[str] = None,
    usage_year_col: Optional[str] = None,
    usage_calendar: Optional[str] = None,
    user: Optional[User] = None,
    public_mode: bool = False,
    enforce_join_rbac: bool = True,
) -> dict[str, Any]:
    """Server-side BPMN drill-down for a step, transition edge, or single object_id trace over 100% of rows."""
    t0 = time.perf_counter()
    sec_bundle: dict[str, Any] = {}
    build_visual_query_sql(
        db,
        ds,
        visual_spec,
        filters,
        rls_clauses,
        rls_params,
        raw_mode=True,
        user=user,
        public_mode=public_mode,
        enforce_join_rbac=enforce_join_rbac,
        security_bundle_out=sec_bundle,
    )
    base_ctes: str = sec_bundle["base_ctes"]
    base_params: list[Any] = sec_bundle["base_params"]
    avail_cols: list[str] = sec_bundle.get("avail_cols") or []
    cols_meta: list[dict[str, Any]] = _enrich_cols_meta(db, ds.id, sec_bundle.get("cols_meta") or [])
    eff_ctx: DataSecurityContext = sec_bundle.get("merged_sec_ctx") or DataSecurityContext(
        "system", [], [], set(), {}, "legacy"
    )
    denied_cols = set(eff_ctx.hidden_columns or set())
    masked_cols = set((eff_ctx.masked_columns or {}).keys())

    ds_mapping = _saved_dataset_mapping_to_bpmn_cfg(db, ds.organization_id, ds.id)
    raw_cfg = resolve_effective_bpmn_config(
        visual_spec, viz_config, avail_cols, cols_meta, field_overrides, dataset_mapping=ds_mapping
    )
    cfg = _sanitize_cfg_for_cls(raw_cfg, denied_cols)

    proc_col: Optional[str] = cfg.get("process_field")
    step_col: Optional[str] = cfg.get("step_field")
    wait_col: Optional[str] = cfg.get("wait_field")
    sla_col: Optional[str] = cfg.get("standard_time_field") or cfg.get("sla_field")
    assignee_col: Optional[str] = cfg.get("assignee_field")
    role_col: Optional[str] = cfg.get("org_post_field") or cfg.get("assignee_role_field")
    req_col: Optional[str] = cfg.get("request_id_field")
    row_id_col: Optional[str] = cfg.get("row_id_field")
    title_col: Optional[str] = cfg.get("request_title_field")
    status_col: Optional[str] = cfg.get("status_field")
    entered_col: Optional[str] = cfg.get("entered_at_field")
    exited_col: Optional[str] = cfg.get("exited_at_field")
    dept_col: Optional[str] = cfg.get("office_field") or cfg.get("department_field")

    if not step_col:
        return {
            "step_name": step_name,
            "from_step": from_step,
            "to_step": to_step,
            "object_id": object_id,
            "process_name": process_name,
            "mapping": cfg,
            "step_summary": {},
            "assignees": [],
            "items": [],
            "object_trace": [],
            "total_items": 0,
            "execution_ms": 0.0,
        }

    eff_proc = None if process_name == "__ALL__" else process_name
    proc_ctes, proc_params = _build_process_filtered_ctes(base_ctes, base_params, proc_col, eff_proc)

    col_t_map = {str(m.get("column_name")): str(m.get("column_type") or "") for m in cols_meta if m.get("column_name")}
    wait_unit = str(cfg.get("wait_unit") or "hours")
    std_unit = str(cfg.get("standard_unit") or wait_unit or "hours")
    disp_unit = str(cfg.get("display_unit") or "hours")
    w_mult = unit_multiplier(wait_unit, disp_unit)
    s_mult = unit_multiplier(std_unit, disp_unit)

    norm_step_col_sql = _sql_norm_col(step_col)
    wait_expr = f"({sql_numeric_expr(wait_col, col_t_map.get(wait_col))} * {w_mult})" if wait_col else "NULL::DOUBLE"
    sla_expr = f"({sql_numeric_expr(sla_col, col_t_map.get(sla_col))} * {s_mult})" if sla_col else "NULL::DOUBLE"
    status_bucket = sql_status_bucket_expr(
        status_col,
        custom_finished=cfg.get("finished_status_values"),
        custom_in_progress=cfg.get("pending_status_values"),
    )
    pending_expr = f"CASE WHEN {status_bucket} = 'in_progress' THEN 1 ELSE 0 END"
    overdue_expr = _overdue_case_expr(wait_expr, sla_expr if sla_col else None, status_col)
    ent_ts_expr = sql_timestamp_expr(entered_col, col_t_map.get(entered_col)) if entered_col else "NULL::TIMESTAMPTZ"

    # Determine drill mode: object_id trace | transition edge | single step
    step_params = list(proc_params)
    if object_id and req_col:
        obj_match = f'TRIM(COALESCE(CAST("{req_col}" AS VARCHAR), \'\')) = ?'
        ord_parts: list[str] = []
        if row_id_col:
            ord_parts.append(f"{sql_numeric_expr(row_id_col, col_t_map.get(row_id_col))} ASC NULLS LAST")
        if entered_col:
            ord_parts.append(f"{ent_ts_expr} ASC NULLS LAST")
        ord_clause = f"ORDER BY {', '.join(ord_parts)}" if ord_parts else ""
        step_cte = (
            f"{proc_ctes}, "
            f"_step_rows AS (SELECT * FROM _proc_base WHERE {obj_match} {ord_clause})"
        )
        step_params.append(str(object_id).strip())
    elif from_step and to_step and req_col:
        obj_key = f"({_sql_norm_col(proc_col)} || '::' || TRIM(COALESCE(CAST(\"{req_col}\" AS VARCHAR), '')))" if (proc_col and not eff_proc) else f'TRIM(COALESCE(CAST("{req_col}" AS VARCHAR), \'\'))'
        ord_parts = []
        if row_id_col:
            ord_parts.append(f"{sql_numeric_expr(row_id_col, col_t_map.get(row_id_col))} ASC NULLS LAST")
        elif entered_col:
            ord_parts.append(f"{ent_ts_expr} ASC NULLS LAST")
        ord_s = ", ".join(ord_parts) if ord_parts else "1 ASC"
        step_cte = (
            f"{proc_ctes}, "
            f"_edge_tagged AS ("
            f"  SELECT *, "
            f"  LAG({norm_step_col_sql}) OVER (PARTITION BY {obj_key} ORDER BY {ord_s}) AS __prev_step "
            f"  FROM _proc_base WHERE {norm_step_col_sql} != ''"
            f"), "
            f"_step_rows AS (SELECT * EXCLUDE (__prev_step) FROM _edge_tagged WHERE __prev_step = ? AND {norm_step_col_sql} = ?)"
        )
        step_params.extend([_norm_py_text(from_step), _norm_py_text(to_step)])
    elif step_name:
        step_cte = (
            f"{proc_ctes}, "
            f"_step_rows AS (SELECT * FROM _proc_base WHERE {norm_step_col_sql} = ?)"
        )
        step_params.append(_norm_py_text(step_name))
    else:
        step_cte = f"{proc_ctes}, _step_rows AS (SELECT * FROM _proc_base)"

    # 1) Step/Edge/Object totals across ALL matching rows
    sum_res = warehouse.execute_query(
        f"WITH {step_cte} "
        f"SELECT COUNT(*) AS total_count, "
        f"SUM({pending_expr}) AS pending_count, "
        f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
        f"ROUND(COALESCE(AVG({wait_expr}), 0), 1) AS avg_wait_hours, "
        f"ROUND(COALESCE(MIN({wait_expr}), 0), 1) AS min_wait_hours, "
        f"ROUND(COALESCE(MEDIAN({wait_expr}), 0), 1) AS median_wait_hours, "
        f"ROUND(COALESCE(QUANTILE_CONT({wait_expr}, 0.95), 0), 1) AS p95_wait_hours, "
        f"ROUND(COALESCE(MAX({wait_expr}), 0), 1) AS max_wait_hours, "
        f"AVG(CASE WHEN {sla_expr} > 0 THEN {sla_expr} END) AS sla_hours, "
        f"COUNT(*) FILTER (WHERE {wait_expr} IS NOT NULL AND {sla_expr} > 0) AS sla_eval_count, "
        f"SUM(CASE WHEN {pending_expr} = 1 AND {overdue_expr} = 1 THEN 1 ELSE 0 END) AS overdue_count, "
        f"SUM({overdue_expr}) AS total_overdue_count "
        f"FROM _step_rows",
        step_params,
    )
    sr = sum_res["rows"][0] if sum_res["rows"] else {}
    sla_eval = _safe_int(sr.get("sla_eval_count"))
    ov_s = _safe_int(sr.get("overdue_count"))
    tot_ov_s = _safe_int(sr.get("total_overdue_count"))
    sla_avg = sr.get("sla_hours")
    step_summary = {
        "step_name": step_name or (f"{from_step} -> {to_step}" if (from_step and to_step) else (object_id or "")),
        "total_count": _safe_int(sr.get("total_count")),
        "pending_count": _safe_int(sr.get("pending_count")),
        "completed_count": _safe_int(sr.get("completed_count")),
        "avg_wait_hours": _safe_float(sr.get("avg_wait_hours"), default=0.0) or 0.0,
        "min_wait_hours": _safe_float(sr.get("min_wait_hours"), default=0.0) or 0.0,
        "median_wait_hours": _safe_float(sr.get("median_wait_hours"), default=0.0) or 0.0,
        "p95_wait_hours": _safe_float(sr.get("p95_wait_hours"), default=0.0) or 0.0,
        "max_wait_hours": _safe_float(sr.get("max_wait_hours"), default=0.0) or 0.0,
        "sla_hours": round(float(sla_avg), 2) if sla_avg is not None else None,
        "overdue_count": ov_s,
        "sla_breach_pct": round((max(ov_s, tot_ov_s) / sla_eval) * 100.0, 1) if sla_eval > 0 else None,
    }

    # 1b) Dual-Mode Monthly Usage Engine preserving Year+Month separation across Jalali & Gregorian calendars
    JALALI_MONTHS_FA = (
        "", "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
        "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
    )
    GREG_MONTHS_FA = (
        "", "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
        "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
    )
    MONTH_NAME_MAP: dict[str, int] = {
        "فروردین": 1, "اردیبهشت": 2, "خرداد": 3, "تیر": 4, "مرداد": 5, "شهریور": 6,
        "مهر": 7, "آبان": 8, "آذر": 9, "دی": 10, "بهمن": 11, "اسفند": 12,
        "farvardin": 1, "ordibehesht": 2, "khordad": 3, "tir": 4, "mordad": 5, "shahrivar": 6,
        "mehr": 7, "aban": 8, "azar": 9, "dey": 10, "bahman": 11, "esfand": 12,
        "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
        "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
        "september": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    }

    cand_date_cols = [
        c for c in avail_cols
        if c not in denied_cols and (
            any(k in col_t_map.get(c, "").upper() for k in ("DATE", "TIME"))
            or any(tok in _norm_py_text(c).lower() for tok in ("تاریخ", "زمان", "date", "time", "entered", "created", "occurred"))
        )
    ]
    cand_month_cols = [
        c for c in avail_cols
        if c not in denied_cols
        and any(tok in _norm_py_text(c).lower() for tok in ("ماه", "month", "period", "دوره", "سال و ماه", "سال_ماه"))
    ]
    cand_year_cols = [
        c for c in avail_cols
        if c not in denied_cols
        and any(tok in _norm_py_text(c).lower() for tok in ("سال", "year"))
        and c not in cand_month_cols
    ]

    eff_usage_date_col = (
        usage_date_col if (usage_date_col and usage_date_col in avail_cols and usage_date_col not in denied_cols)
        else (cfg.get("usage_date_col") if (cfg.get("usage_date_col") in avail_cols and cfg.get("usage_date_col") not in denied_cols)
              else (entered_col or (cand_date_cols[0] if cand_date_cols else None)))
    )
    eff_usage_month_col = (
        usage_month_col if (usage_month_col and usage_month_col in avail_cols and usage_month_col not in denied_cols)
        else (cfg.get("usage_month_col") if (cfg.get("usage_month_col") in avail_cols and cfg.get("usage_month_col") not in denied_cols)
              else (cand_month_cols[0] if cand_month_cols else None))
    )
    eff_usage_year_col = (
        usage_year_col if (usage_year_col and usage_year_col in avail_cols and usage_year_col not in denied_cols)
        else (cfg.get("usage_year_col") if (cfg.get("usage_year_col") in avail_cols and cfg.get("usage_year_col") not in denied_cols)
              else (cand_year_cols[0] if cand_year_cols else None))
    )
    eff_usage_mode = usage_mode or cfg.get("usage_mode") or ("date_column" if eff_usage_date_col else ("month_column" if eff_usage_month_col else "date_column"))
    if eff_usage_mode not in ("date_column", "month_column"):
        eff_usage_mode = "date_column"
    eff_calendar = usage_calendar or cfg.get("usage_calendar") or "auto"
    if eff_calendar not in ("auto", "jalali", "gregorian"):
        eff_calendar = "auto"

    monthly_buckets: list[dict[str, Any]] = []
    year_month_separated = True

    if eff_usage_mode == "month_column" and eff_usage_month_col:
        try:
            year_sql_expr = "NULL::VARCHAR"
            has_sep_year = False
            if eff_usage_year_col:
                year_sql_expr = f'TRIM(COALESCE(CAST("{eff_usage_year_col}" AS VARCHAR), \'\'))'
                has_sep_year = True
            elif eff_usage_date_col:
                d_ts_expr = sql_timestamp_expr(eff_usage_date_col, col_t_map.get(eff_usage_date_col))
                year_sql_expr = f"CAST(CAST({d_ts_expr} AS DATE) AS VARCHAR)"
                has_sep_year = True

            m_sql = (
                f"WITH {step_cte} "
                f'SELECT TRIM(COALESCE(CAST("{eff_usage_month_col}" AS VARCHAR), \'\')) AS m_raw, '
                f"{year_sql_expr} AS y_raw, "
                f"COUNT(*) AS total_count, "
                f"SUM({pending_expr}) AS pending_count, "
                f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
                f"COALESCE(SUM({wait_expr}), 0.0) AS sum_wait, "
                f"COUNT({wait_expr}) AS wait_cnt, "
                f"SUM({overdue_expr}) AS overdue_count "
                f"FROM _step_rows "
                f'WHERE TRIM(COALESCE(CAST("{eff_usage_month_col}" AS VARCHAR), \'\')) != \'\' '
                f"GROUP BY 1, 2 "
                f"LIMIT 2000"
            )
            m_res = warehouse.execute_query(m_sql, step_params, limit=2000)
            agg_m: dict[tuple[int, int, str], dict[str, Any]] = {}
            any_year_seen = False

            for mr in m_res["rows"]:
                m_raw = normalize_digits(mr.get("m_raw") or "")
                y_raw = normalize_digits(mr.get("y_raw") or "")
                low_m = _norm_py_text(m_raw).lower()

                yr_num: Optional[int] = None
                mo_num: Optional[int] = None
                # 1) Embedded YYYY/MM, YYYY-MM, or YYYYMM inside Month column itself
                ym_match = re.search(r"\b(1[34]\d\d|19\d\d|20\d\d)\s*[/\-_\s]?\s*(1[0-2]|0?[1-9])\b", low_m)
                if ym_match:
                    yr_num = int(ym_match.group(1))
                    mo_num = int(ym_match.group(2))
                else:
                    y_only_in_m = re.search(r"\b(1[34]\d\d|19\d\d|20\d\d)\b", low_m)
                    if y_only_in_m:
                        yr_num = int(y_only_in_m.group(1))
                    for m_tok, m_idx in MONTH_NAME_MAP.items():
                        if m_tok in low_m:
                            mo_num = m_idx
                            break
                    if mo_num is None:
                        digits_only = re.sub(r"\b(1[34]\d\d|19\d\d|20\d\d)\b", "", low_m).strip()
                        d_m = re.search(r"\b(1[0-2]|0?[1-9])\b", digits_only)
                        if d_m:
                            mo_num = int(d_m.group(1))

                if yr_num is None and y_raw:
                    # Could be YYYY-MM-DD from date column OR pure YYYY from year column
                    iso_d = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", y_raw)
                    if iso_d:
                        gy, gm, gd = int(iso_d.group(1)), int(iso_d.group(2)), int(iso_d.group(3))
                        if eff_calendar == "gregorian":
                            yr_num = gy
                        else:
                            jy, _, _ = gregorian_to_jalali(gy, gm, gd)
                            yr_num = jy
                    else:
                        ym2 = re.search(r"\b(1[34]\d\d|19\d\d|20\d\d)\b", y_raw)
                        if ym2:
                            yr_num = int(ym2.group(1))

                if yr_num is not None:
                    any_year_seen = True
                sort_y = yr_num if yr_num is not None else 0
                sort_m = mo_num if (mo_num is not None and 1 <= mo_num <= 12) else 99
                pkey = f"{yr_num:04d}-{mo_num:02d}" if (yr_num is not None and mo_num is not None and 1 <= mo_num <= 12) else (f"{yr_num:04d}-{low_m}" if yr_num is not None else low_m)
                if mo_num and 1 <= mo_num <= 12:
                    is_greg_yr = (yr_num is not None and yr_num >= 1900) or eff_calendar == "gregorian"
                    mname = GREG_MONTHS_FA[mo_num] if is_greg_yr else JALALI_MONTHS_FA[mo_num]
                    plabel = f"{mname} {yr_num}" if yr_num is not None else mname
                else:
                    mname = m_raw
                    plabel = f"{m_raw} {yr_num}" if yr_num is not None else m_raw

                bk = (sort_y, sort_m, pkey)
                cur = agg_m.setdefault(
                    bk,
                    {
                        "period_key": pkey,
                        "period_label": plabel,
                        "year": yr_num,
                        "month": mo_num,
                        "month_name_fa": mname,
                        "total_count": 0,
                        "pending_count": 0,
                        "completed_count": 0,
                        "overdue_count": 0,
                        "_sum_wait": 0.0,
                        "_wait_cnt": 0,
                    },
                )
                cur["total_count"] += _safe_int(mr.get("total_count"))
                cur["pending_count"] += _safe_int(mr.get("pending_count"))
                cur["completed_count"] += _safe_int(mr.get("completed_count"))
                cur["overdue_count"] += _safe_int(mr.get("overdue_count"))
                cur["_sum_wait"] += float(mr.get("sum_wait") or 0.0)
                cur["_wait_cnt"] += _safe_int(mr.get("wait_cnt"))

            year_month_separated = bool(any_year_seen or has_sep_year)
            for bk in sorted(agg_m.keys()):
                item = agg_m[bk]
                wc = item.pop("_wait_cnt")
                sw = item.pop("_sum_wait")
                item["avg_wait_hours"] = round(sw / wc, 1) if wc > 0 else 0.0
                monthly_buckets.append(item)
        except Exception:
            monthly_buckets = []
    elif eff_usage_date_col:
        try:
            d_ts_expr = sql_timestamp_expr(eff_usage_date_col, col_t_map.get(eff_usage_date_col))
            day_sql = (
                f"WITH {step_cte} "
                f"SELECT CAST({d_ts_expr} AS DATE) AS d_day, "
                f"COUNT(*) AS total_count, "
                f"SUM({pending_expr}) AS pending_count, "
                f"(COUNT(*) - SUM({pending_expr})) AS completed_count, "
                f"COALESCE(SUM({wait_expr}), 0.0) AS sum_wait, "
                f"COUNT({wait_expr}) AS wait_cnt, "
                f"SUM({overdue_expr}) AS overdue_count "
                f"FROM _step_rows "
                f"WHERE {d_ts_expr} IS NOT NULL "
                f"GROUP BY 1 ORDER BY 1 ASC LIMIT 4500"
            )
            d_res = warehouse.execute_query(day_sql, step_params, limit=4500)
            if eff_calendar == "auto":
                jf_map = _detect_jalali_flags(step_cte, step_params, [eff_usage_date_col], col_t_map)
                use_jalali = bool(jf_map.get(eff_usage_date_col, False))
            else:
                use_jalali = eff_calendar == "jalali"
            agg_d: dict[tuple[int, int], dict[str, Any]] = {}
            for dr in d_res["rows"]:
                raw_day = dr.get("d_day")
                if raw_day is None:
                    continue
                if isinstance(raw_day, _dt.datetime):
                    gdate = raw_day.date()
                elif isinstance(raw_day, _dt.date):
                    gdate = raw_day
                else:
                    gdate = _dt.date.fromisoformat(str(raw_day)[:10])

                if use_jalali:
                    yr, mo, _ = gregorian_to_jalali(gdate.year, gdate.month, gdate.day)
                    mname = JALALI_MONTHS_FA[mo]
                else:
                    yr, mo = gdate.year, gdate.month
                    mname = GREG_MONTHS_FA[mo]

                bk = (yr, mo)
                cur = agg_d.setdefault(
                    bk,
                    {
                        "period_key": f"{yr:04d}-{mo:02d}",
                        "period_label": f"{mname} {yr}",
                        "year": yr,
                        "month": mo,
                        "month_name_fa": mname,
                        "total_count": 0,
                        "pending_count": 0,
                        "completed_count": 0,
                        "overdue_count": 0,
                        "_sum_wait": 0.0,
                        "_wait_cnt": 0,
                    },
                )
                cur["total_count"] += _safe_int(dr.get("total_count"))
                cur["pending_count"] += _safe_int(dr.get("pending_count"))
                cur["completed_count"] += _safe_int(dr.get("completed_count"))
                cur["overdue_count"] += _safe_int(dr.get("overdue_count"))
                cur["_sum_wait"] += float(dr.get("sum_wait") or 0.0)
                cur["_wait_cnt"] += _safe_int(dr.get("wait_cnt"))

            for bk in sorted(agg_d.keys()):
                item = agg_d[bk]
                wc = item.pop("_wait_cnt")
                sw = item.pop("_sum_wait")
                item["avg_wait_hours"] = round(sw / wc, 1) if wc > 0 else 0.0
                monthly_buckets.append(item)
        except Exception:
            monthly_buckets = []

    timeline: list[dict[str, Any]] = [
        {
            "period": b["period_key"],
            "period_label": b["period_label"],
            "total_count": b["total_count"],
            "pending_count": b["pending_count"],
            "completed_count": b["completed_count"],
            "avg_wait_hours": b["avg_wait_hours"],
            "overdue_count": b["overdue_count"],
        }
        for b in monthly_buckets
    ]
    step_monthly_usage = {
        "mode": eff_usage_mode,
        "date_column": eff_usage_date_col,
        "month_column": eff_usage_month_col,
        "year_column": eff_usage_year_col,
        "calendar": (
            eff_calendar
            if eff_calendar in ("jalali", "gregorian")
            else ("jalali" if (monthly_buckets and (monthly_buckets[0].get("year") or 0) < 1900) else "gregorian")
        ),
        "year_month_separated": year_month_separated,
        "buckets": monthly_buckets,
        "candidate_date_columns": cand_date_cols,
        "candidate_month_columns": cand_month_cols,
        "candidate_year_columns": cand_year_cols,
    }

    # 2) Full cartable assignees list across 100% of matching rows (strictly CLS-checked!)
    assignees: list[dict[str, Any]] = []
    if assignee_col and assignee_col not in denied_cols:
        role_safe = role_col if (role_col and role_col not in denied_cols) else None
        role_proj = f', CAST("{role_safe}" AS VARCHAR) AS "{role_safe}"' if role_safe else ""
        role_grp = ", 2" if role_safe else ""
        assg_sql = (
            f"WITH {step_cte} "
            f"SELECT CAST(\"{assignee_col}\" AS VARCHAR) AS \"{assignee_col}\"{role_proj}, "
            f"COUNT(*) AS total_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"ROUND(COALESCE(AVG(CASE WHEN {pending_expr} = 1 THEN {wait_expr} END), AVG({wait_expr}), 0), 1) AS avg_wait_hours, "
            f"ROUND(COALESCE(MAX(CASE WHEN {pending_expr} = 1 THEN {wait_expr} END), MAX({wait_expr}), 0), 1) AS max_wait_hours, "
            f"SUM(CASE WHEN {pending_expr} = 1 AND {overdue_expr} = 1 THEN 1 ELSE 0 END) AS overdue_count "
            f"FROM _step_rows "
            f"GROUP BY 1{role_grp} "
            f"ORDER BY pending_count DESC, avg_wait_hours DESC, total_count DESC "
            f"LIMIT 200"
        )
        a_res = warehouse.execute_query(assg_sql, step_params)
        vis_a_cols, masked_a = apply_cls_and_masking(a_res["columns"], a_res["rows"], eff_ctx)
        for ar in masked_a:
            aname = str(ar.get(assignee_col) or "").strip() or "تخصیص‌نیافته"
            assignees.append(
                {
                    "assigneeName": aname,
                    "assigneeRole": str(ar.get(role_safe) or "").strip() if (role_safe and role_safe in vis_a_cols) else "",
                    "pendingCount": _safe_int(ar.get("pending_count")),
                    "totalCount": _safe_int(ar.get("total_count")),
                    "avgWaitHours": _safe_float(ar.get("avg_wait_hours"), default=0.0) or 0.0,
                    "maxWaitHours": _safe_float(ar.get("max_wait_hours"), default=0.0) or 0.0,
                    "overdueCount": _safe_int(ar.get("overdue_count")),
                }
            )
    else:
        assignees = [
            {
                "assigneeName": "کارتابل عمومی",
                "assigneeRole": "",
                "pendingCount": step_summary["pending_count"],
                "totalCount": step_summary["total_count"],
                "avgWaitHours": step_summary["avg_wait_hours"],
                "maxWaitHours": step_summary["max_wait_hours"],
                "overdueCount": step_summary["overdue_count"],
            }
        ]

    # 3) Paginated individual cartable items (NEVER allow search oracle over denied OR masked columns!)
    item_where_parts: list[str] = []
    item_params = list(step_params)
    if pending_only and status_col:
        item_where_parts.append(f"({pending_expr}) = 1")
    if status_filter and status_filter in ("finished", "in_progress", "unknown") and status_col:
        item_where_parts.append(f"{status_bucket} = ?")
        item_params.append(status_filter)
    if sla_status == "overdue" and sla_col:
        item_where_parts.append(f"({overdue_expr}) = 1")
    elif sla_status == "within_sla" and sla_col:
        item_where_parts.append(f"({overdue_expr}) = 0 AND {sla_expr} > 0 AND {wait_expr} IS NOT NULL")

    if assignee_name and assignee_col and assignee_col not in denied_cols and assignee_col not in masked_cols:
        norm_assg_col_sql = _sql_norm_col(assignee_col)
        if assignee_name == "تخصیص‌نیافته":
            item_where_parts.append(f"({norm_assg_col_sql} = '')")
        else:
            item_where_parts.append(f"({norm_assg_col_sql} = ?)")
            item_params.append(_norm_py_text(assignee_name))
    if search and search.strip():
        q_like = f"%{search.strip()}%"
        # Strictly exclude BOTH CLS-denied AND dynamically masked columns to eliminate search oracles
        search_cols = [
            c
            for c in (req_col, title_col, assignee_col, dept_col, status_col, step_col)
            if c and c not in denied_cols and c not in masked_cols
        ]
        if search_cols:
            or_clauses = [f'CAST("{c}" AS VARCHAR) ILIKE ?' for c in search_cols]
            item_where_parts.append(f"({' OR '.join(or_clauses)})")
            item_params.extend([q_like] * len(or_clauses))

    item_where_sql = f"WHERE {' AND '.join(item_where_parts)}" if item_where_parts else ""
    safe_limit = max(1, min(int(limit), 500))
    safe_offset = max(0, int(offset))

    cnt_items_res = warehouse.execute_query(
        f"WITH {step_cte} SELECT COUNT(*) AS cnt FROM _step_rows {item_where_sql}",
        item_params,
    )
    total_items = _safe_int(cnt_items_res["rows"][0]["cnt"]) if cnt_items_res["rows"] else 0

    order_parts: list[str] = []
    if object_id:
        if row_id_col:
            order_parts.append(f"{sql_numeric_expr(row_id_col, col_t_map.get(row_id_col))} ASC NULLS LAST")
        if entered_col:
            order_parts.append(f"{ent_ts_expr} ASC NULLS LAST")
    else:
        if wait_col:
            order_parts.append(f"{wait_expr} DESC NULLS LAST")
        if req_col:
            order_parts.append(f'CAST("{req_col}" AS VARCHAR) ASC')
        if entered_col:
            order_parts.append(f'CAST("{entered_col}" AS VARCHAR) ASC')
        if step_col:
            order_parts.append(f'CAST("{step_col}" AS VARCHAR) ASC')
    order_sql = f"ORDER BY {', '.join(order_parts)}" if order_parts else ""
    raw_items_res = warehouse.execute_query(
        f"WITH {step_cte} SELECT * FROM _step_rows {item_where_sql} {order_sql} LIMIT {safe_limit} OFFSET {safe_offset}",
        item_params,
    )
    vis_cols, masked_items = apply_cls_and_masking(raw_items_res["columns"], raw_items_res["rows"], eff_ctx)

    items: list[dict[str, Any]] = []
    for idx, r in enumerate(masked_items):
        w_val = _safe_float(r.get(wait_col), digits=2, default=0.0) if wait_col else 0.0
        if w_val is not None and wait_col:
            w_val = round(w_val * w_mult, 2)
        s_raw = _safe_float(r.get(sla_col), digits=2, default=None) if sla_col else None
        s_val = round(s_raw * s_mult, 2) if (s_raw is not None and s_raw > 0) else None
        st_str = str(r.get(status_col) or "در انتظار اقدام") if status_col else "در انتظار اقدام"
        st_bucket = classify_status(
            st_str,
            custom_finished=cfg.get("finished_status_values"),
            custom_in_progress=cfg.get("pending_status_values"),
        )
        is_pend = st_bucket == "in_progress"
        st_low = st_str.strip().lower()
        is_over = (
            (s_val is not None and w_val is not None and w_val > s_val)
            or ("تاخیر" in st_str)
            or ("تأخیر" in st_str)
            or ("overdue" in st_low)
        )
        aname = (
            (str(r.get(assignee_col) or "").strip() or "تخصیص‌نیافته")
            if assignee_col and assignee_col in vis_cols
            else "کارتابل عمومی"
        )
        items.append(
            {
                "requestId": str(r.get(req_col) or f"REQ-{safe_offset + idx + 1}") if (req_col and req_col in vis_cols) else f"REQ-{safe_offset + idx + 1}",
                "requestTitle": str(r.get(title_col) or "").strip() if (title_col and title_col in vis_cols) else "",
                "stepName": str(r.get(step_col) or step_name or "").strip(),
                "assigneeName": aname,
                "assigneeRole": str(r.get(role_col) or "").strip() if role_col and role_col in vis_cols else "",
                "department": str(r.get(dept_col) or "").strip() if dept_col and dept_col in vis_cols else "",
                "status": st_str,
                "statusBucket": st_bucket,
                "isPending": is_pend,
                "waitHours": w_val if w_val is not None else 0.0,
                "slaHours": s_val,
                "isOverdue": is_over,
                "enteredAt": str(r.get(entered_col) or "").strip() if entered_col and entered_col in vis_cols else "",
                "exitedAt": str(r.get(exited_col) or "").strip() if exited_col and exited_col in vis_cols else "",
                "rawRow": r,
            }
        )

    return {
        "step_name": step_name,
        "from_step": from_step,
        "to_step": to_step,
        "object_id": object_id,
        "process_name": eff_proc,
        "mapping": cfg,
        "available_columns": vis_cols,
        "step_summary": step_summary,
        "timeline": timeline,
        "step_monthly_usage": step_monthly_usage,
        "assignees": assignees,
        "items": items,
        "object_trace": items if object_id else [],
        "total_items": total_items,
        "limit": safe_limit,
        "offset": safe_offset,
        "execution_ms": round((time.perf_counter() - t0) * 1000, 3),
    }
