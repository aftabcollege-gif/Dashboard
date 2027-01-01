"""Advanced Server-Side Enterprise Data Table Engine.

Capabilities:
- 3 independent analysis grains:
  * 'process_type' (1 row per process name: independent instances, step counts, in-progress/finished/unknown, wait stats)
  * 'process_instance' / 'case' (1 row per object_id with deterministic status & aggregated wait)
  * 'process_step' / 'row' (individual event/step rows)
- Separate Step Wait Time vs Aggregated Instance Wait Time with explicit labeling.
- Wait time stats (Mean, Median, P90, Min, Max, Sum, Valid Sample Count) across All / In-Progress / Finished.
- Explicit NULL, negative, duplicate row handling without ever recomputing wait from entry/exit timestamps.
- Multi-column server-side sorting (with NULLS LAST/FIRST, preserved across pagination & drill-down).
- Multi-level server-side Group By with Count, Sum, Mean, Median, P90, group sorting, and group expansion.
- Computed columns with AST validation, custom column formatting/width/alignment/pinning/labels.
- Strictly executes AFTER Pre-SQL RLS, Mandatory Org Chart Scope, CLS, and Column Masking.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.config import settings
from app.core.rls_cls import (
    DataSecurityContext,
    apply_cls_and_masking,
    build_data_security_context,
    build_public_data_security_context,
    build_security_projection_and_where,
    is_safe_column_ident,
)
from app.core.sql_guard import validate_formula_ast
from app.engines.drill_engine import normalize_analysis_unit
from app.engines.filter_engine import compile_filters_to_sql
from app.engines.formula_engine import expand_jalali_sql_calls
from app.engines.process_contract import (
    _detect_col_types,
    _detect_jalali_flags,
    build_canonical_case_cte_sql,
    sql_numeric_expr,
    suggest_canonical_mapping,
)
from app.engines.warehouse import warehouse
from app.models.data import Dataset
from app.models.identity import User

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

DEFAULT_PROCESS_TYPE_LABELS_FA: dict[str, str] = {
    "process_name": "نام فرایند",
    "independent_count": "تعداد اجرای مستقل",
    "step_count": "تعداد رکورد گام‌ها",
    "in_progress_count": "درگردش",
    "finished_count": "خاتمه‌یافته",
    "unknown_count": "نامشخص / مبهم",
    "total_count": "کل اجراها",
    "ambiguous_case_count": "پرونده‌های ناقص/مبهم",
    "avg_wait": "میانگین انتظار (کل اجراها)",
    "median_wait": "میانه انتظار (کل اجراها)",
    "p90_wait": "صدک ۹۰ انتظار (کل اجراها)",
    "min_wait": "کمینه انتظار (کل اجراها)",
    "max_wait": "بیشینه انتظار (کل اجراها)",
    "sum_wait": "مجموع انتظار (کل اجراها)",
    "valid_wait_count": "تعداد نمونه معتبر (کل)",
    "in_progress_avg_wait": "میانگین انتظار (درگردش)",
    "in_progress_median_wait": "میانه انتظار (درگردش)",
    "in_progress_p90_wait": "صدک ۹۰ انتظار (درگردش)",
    "in_progress_min_wait": "کمینه انتظار (درگردش)",
    "in_progress_max_wait": "بیشینه انتظار (درگردش)",
    "in_progress_sum_wait": "مجموع انتظار (درگردش)",
    "in_progress_valid_wait_count": "نمونه معتبر (درگردش)",
    "finished_avg_wait": "میانگین انتظار (خاتمه‌یافته)",
    "finished_median_wait": "میانه انتظار (خاتمه‌یافته)",
    "finished_p90_wait": "صدک ۹۰ انتظار (خاتمه‌یافته)",
    "finished_min_wait": "کمینه انتظار (خاتمه‌یافته)",
    "finished_max_wait": "بیشینه انتظار (خاتمه‌یافته)",
    "finished_sum_wait": "مجموع انتظار (خاتمه‌یافته)",
    "finished_valid_wait_count": "نمونه معتبر (خاتمه‌یافته)",
    "step_avg_wait": "میانگین انتظار گام‌ها",
    "step_median_wait": "میانه انتظار گام‌ها",
    "step_p90_wait": "صدک ۹۰ انتظار گام‌ها",
    "step_min_wait": "کمینه انتظار گام‌ها",
    "step_max_wait": "بیشینه انتظار گام‌ها",
    "step_sum_wait": "مجموع انتظار گام‌ها",
    "step_valid_wait_count": "تعداد نمونه معتبر گام‌ها",
}

DEFAULT_CASE_LABELS_FA: dict[str, str] = {
    "object_id": "شناسه درخواست (پرونده)",
    "process_name": "نام فرایند",
    "current_step": "گام فعلی",
    "current_status": "وضعیت فعلی پرونده",
    "step_count": "تعداد گام‌ها",
    "distinct_steps_count": "گام‌های متمایز",
    "total_wait": "انتظار تجمیعی پرونده (مجموع گام‌ها)",
    "avg_wait": "میانگین انتظار گام‌های پرونده",
    "median_wait": "میانه انتظار گام‌های پرونده",
    "p90_wait": "صدک ۹۰ انتظار گام‌های پرونده",
    "min_wait": "کمینه انتظار گام‌های پرونده",
    "max_wait": "بیشینه انتظار گام‌های پرونده",
    "valid_wait_count": "نمونه‌های معتبر انتظار",
    "invalid_wait_count": "مقادیر نامعتبر/خالی انتظار",
    "first_entered_at": "اولین زمان ورود",
    "last_exited_at": "آخرین زمان خروج",
    "latest_assignee": "آخرین اقدام‌کننده",
    "latest_org_post": "آخرین پست سازمانی",
    "latest_office": "دفتر محل خدمت",
    "latest_deputy": "معاونت محل خدمت",
    "steps_trail": "مسیر طی‌شده",
    "data_quality_flag": "وضعیت کیفیت داده پرونده",
}


def _is_numeric_duck_type(dtype: str) -> bool:
    up = (dtype or "").upper()
    return any(tok in up for tok in ("INT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL", "HUGEINT", "BIGINT"))


def _normalize_column_filters(column_filters: Any) -> list[dict[str, Any]]:
    """Accepts either dict[col -> cfg] or list[{field_name, operator, value}]."""
    out: list[dict[str, Any]] = []
    if isinstance(column_filters, dict):
        for cf_col, cf_val in column_filters.items():
            if not is_safe_column_ident(cf_col):
                continue
            if cf_val is None or cf_val == "" or (isinstance(cf_val, list) and not cf_val):
                continue
            if isinstance(cf_val, dict):
                op = str(cf_val.get("operator") or "contains").lower()
                val = cf_val.get("value")
                if op not in ("is_null", "not_null", "is_empty", "not_empty") and (val is None or val == ""):
                    continue
                out.append({"field_name": cf_col, "operator": op, "value": val, "is_active": True})
            elif isinstance(cf_val, list):
                out.append({"field_name": cf_col, "operator": "in", "value": cf_val, "is_active": True})
            else:
                out.append({"field_name": cf_col, "operator": "contains", "value": str(cf_val), "is_active": True})
    elif isinstance(column_filters, list):
        for item in column_filters:
            if not isinstance(item, dict):
                continue
            fn = str(item.get("field_name") or item.get("field") or "").strip()
            if not fn or not is_safe_column_ident(fn):
                continue
            op = str(item.get("operator") or "contains").lower()
            val = item.get("value")
            if op not in ("is_null", "not_null", "is_empty", "not_empty") and (val is None or val == ""):
                continue
            out.append({"field_name": fn, "operator": op, "value": val, "is_active": True})
    return out


def _normalize_sort_specs(
    sort_specs: Optional[list[dict[str, Any]]],
    sort_by: Optional[str],
    sort_dir: str,
    ts: dict[str, Any],
    vs: dict[str, Any],
) -> list[dict[str, str]]:
    specs: list[dict[str, str]] = []
    raw_list = sort_specs if sort_specs is not None else ts.get("default_sort_specs")
    if isinstance(raw_list, list) and len(raw_list) > 0:
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            fld = str(item.get("field") or item.get("column") or "").strip()
            if not fld or not is_safe_column_ident(fld):
                continue
            d = "ASC" if str(item.get("dir") or item.get("direction") or "DESC").upper() == "ASC" else "DESC"
            nulls = "FIRST" if str(item.get("nulls") or "LAST").upper() == "FIRST" else "LAST"
            specs.append({"field": fld, "dir": d, "nulls": nulls})
        return specs

    eff_col = sort_by or ts.get("sort_by") or vs.get("sort_by") or vs.get("order_by")
    eff_dir = "ASC" if str(sort_dir or ts.get("sort_dir") or vs.get("sort_dir") or "DESC").upper() == "ASC" else "DESC"
    if eff_col and is_safe_column_ident(str(eff_col)):
        specs.append({"field": str(eff_col), "dir": eff_dir, "nulls": "LAST"})
    return specs


def _build_computed_columns_sql(
    computed_columns: Any,
    avail_cols: set[str],
    hidden_cols: set[str],
    *,
    raw_base_cols: Optional[set[str]] = None,
    is_summary_grain: bool = False,
) -> tuple[list[str], dict[str, str], dict[str, str], dict[str, dict[str, Any]]]:
    """Validates computed column formulas and builds SQL projection aliases."""
    exprs: list[str] = []
    types: dict[str, str] = {}
    labels: dict[str, str] = {}
    formats: dict[str, dict[str, Any]] = {}
    if not isinstance(computed_columns, list):
        return exprs, types, labels, formats

    running_avail = set(avail_cols)
    for item in computed_columns:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or item.get("name") or "").strip()
        formula = str(item.get("formula") or item.get("expression") or "").strip()
        if not key or not formula or not is_safe_column_ident(key):
            continue
        if key in hidden_cols:
            raise PermissionError(f"Access denied to hidden column '{key}' in computed column")
        expanded = expand_jalali_sql_calls(formula)
        for hc in hidden_cols:
            if re.search(rf'(?<![A-Za-z0-9_]){re.escape(hc)}(?![A-Za-z0-9_])', expanded):
                raise PermissionError(f"Access denied to hidden column '{hc}' in computed column")
        try:
            validate_formula_ast(expanded, allowed_columns=running_avail)
        except ValueError:
            if is_summary_grain and raw_base_cols:
                # If formula is valid against raw step columns but not present on summary grain, skip gracefully
                validate_formula_ast(expanded, allowed_columns=running_avail | raw_base_cols)
                continue
            raise
        exprs.append(f'({expanded}) AS "{key}"')
        running_avail.add(key)
        types[key] = "DOUBLE" if str(item.get("data_type") or "number").lower() in ("number", "numeric", "double", "percentage", "currency") else "VARCHAR"
        title = str(item.get("title") or item.get("label") or "").strip()
        if title:
            labels[key] = title
        if item.get("format") or item.get("decimals") is not None or item.get("unit"):
            formats[key] = {
                "format": str(item.get("format") or "number"),
                "decimals": item.get("decimals", 2),
                "unit": item.get("unit") or "",
            }
    return exprs, types, labels, formats


def execute_enterprise_table_query(
    db: Session,
    dataset: Dataset,
    *,
    user: Optional[User] = None,
    public_mode: bool = False,
    table_settings: Optional[dict[str, Any]] = None,
    visual_spec: Optional[dict[str, Any]] = None,
    filters: Optional[list[dict[str, Any]]] = None,
    composite_filter: Optional[dict[str, Any]] = None,
    label_overrides: Optional[dict[str, str]] = None,
    analysis_unit: Optional[str] = None,
    page: int = 1,
    page_size: Optional[int] = None,
    sort_by: Optional[str] = None,
    sort_dir: str = "DESC",
    sort_specs: Optional[list[dict[str, Any]]] = None,
    search: Optional[str] = None,
    column_filters: Any = None,
    group_by: Optional[list[str]] = None,
    group_path: Optional[list[dict[str, Any]]] = None,
    group_sort_by: Optional[str] = None,
    group_sort_dir: str = "DESC",
    export_limit: Optional[int] = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    if not dataset or not IDENT_RE.match(dataset.warehouse_table or ""):
        raise ValueError("Invalid dataset or warehouse table")

    ts = dict(table_settings or {})
    vs = dict(visual_spec or {})

    raw_unit_token = analysis_unit or ts.get("analysis_unit") or vs.get("analysis_unit") or "row"
    legacy_unit = normalize_analysis_unit(raw_unit_token, preserve_canonical=False) or "row"
    canonical_unit = normalize_analysis_unit(raw_unit_token, preserve_canonical=True) or "process_step"
    # Keep caller's token style if they passed 'row'/'case', otherwise return canonical or legacy cleanly
    eff_unit_out = (
        str(raw_unit_token).strip().lower()
        if str(raw_unit_token).strip().lower() in ("row", "case", "process_type", "process_instance", "process_step")
        else canonical_unit
    )

    # 1. Pre-SQL Security Context (RLS + Mandatory Org Scope + CLS + Masking)
    if user is not None:
        sec_ctx = build_data_security_context(db, user, dataset.id)
    elif public_mode:
        sec_ctx = build_public_data_security_context(db, dataset.organization_id, dataset.id)
    else:
        sec_ctx = DataSecurityContext("sys", [], [], set(), {}, "sys")

    cols_meta = warehouse.describe_table(dataset.warehouse_table)
    sub_sql, sub_params, visible_cols = build_security_projection_and_where(
        dataset.warehouse_table, cols_meta, sec_ctx, source_schema="main"
    )
    vis_set = set(visible_cols)
    col_type_map = {
        str(m.get("column_name")): str(m.get("column_type") or "VARCHAR")
        for m in cols_meta
        if m.get("column_name") in vis_set
    }

    # 2. Apply Dashboard/Widget/Composite/Drill filters onto the secured base rows
    eff_filters = list(filters or [])
    eff_comp = composite_filter if composite_filter is not None else vs.get("composite_filter")
    for flt in eff_filters:
        if isinstance(flt, dict) and flt.get("is_active") is not False:
            fn = str(flt.get("field_name") or flt.get("field") or "").strip()
            if fn and fn in sec_ctx.hidden_columns:
                raise PermissionError(f"Access denied to hidden column '{fn}'")

    def _assert_no_hidden_in_comp(node: Any) -> None:
        if not isinstance(node, dict):
            return
        fn = str(node.get("field_name") or node.get("field") or "").strip()
        if fn and fn in sec_ctx.hidden_columns:
            raise PermissionError(f"Access denied to hidden column '{fn}'")
        for ch in node.get("children") or node.get("rules") or node.get("conditions") or []:
            _assert_no_hidden_in_comp(ch)

    _assert_no_hidden_in_comp(eff_comp)

    compiled = compile_filters_to_sql(eff_filters, available_columns=vis_set, composite_filter=eff_comp)
    base_where_sql = f"WHERE {' AND '.join(compiled['where_clauses'])}" if compiled["where_clauses"] else ""
    base_ctes = f"_tbl_sec AS ({sub_sql}), _proc_raw AS (SELECT * FROM _tbl_sec {base_where_sql})"
    base_params = list(sub_params) + list(compiled["params"])

    # Optional exact duplicate row suppression before process aggregation
    dedup_exact = bool(ts.get("dedup_exact_rows", False))
    if dedup_exact and visible_cols:
        part_cols = ", ".join(f'"{c}"' for c in visible_cols[:24])
        base_ctes += f", _proc_base AS (SELECT * FROM _proc_raw QUALIFY ROW_NUMBER() OVER (PARTITION BY {part_cols}) = 1)"
    else:
        base_ctes += ", _proc_base AS (SELECT * FROM _proc_raw)"

    # 3. Switch among the 3 independent analysis grains:
    #    - 'process_type' (one row per process name)
    #    - 'case' / 'process_instance' (one row per object_id)
    #    - 'row' / 'process_step' (raw step/event rows)
    eff_table_cte = "_proc_base"
    eff_cols: list[str] = list(visible_cols)
    eff_types: dict[str, str] = dict(col_type_map)
    extra_cte_sql = ""
    extra_cte_params: list[Any] = []
    wait_agg_mode = str(ts.get("wait_aggregation_mode") or "case_total").strip().lower()
    if wait_agg_mode not in ("case_total", "step", "both"):
        wait_agg_mode = "case_total"

    suggested = suggest_canonical_mapping(
        [{"name": c} for c in visible_cols],
        existing_mapping={
            **(vs.get("process_mapping") or {}),
            **({"request_id_field": vs.get("case_id_field")} if vs.get("case_id_field") else {}),
            **({"request_id_field": vs.get("request_id_field")} if vs.get("request_id_field") else {}),
            **({"request_id_field": ts.get("case_id_field")} if ts.get("case_id_field") else {}),
            **({"process_field": vs.get("process_field")} if vs.get("process_field") else {}),
            **({"process_field": ts.get("process_field")} if ts.get("process_field") else {}),
            **({"step_field": vs.get("step_field")} if vs.get("step_field") else {}),
            **({"step_field": ts.get("step_field")} if ts.get("step_field") else {}),
            **({"wait_field": vs.get("wait_field")} if vs.get("wait_field") else {}),
            **({"wait_field": ts.get("wait_field")} if ts.get("wait_field") else {}),
            **({"status_field": vs.get("status_field")} if vs.get("status_field") else {}),
            **({"status_field": ts.get("status_field")} if ts.get("status_field") else {}),
            **({"entered_at_field": vs.get("entered_at_field")} if vs.get("entered_at_field") else {}),
            **({"exited_at_field": vs.get("exited_at_field")} if vs.get("exited_at_field") else {}),
            **({"assignee_field": vs.get("assignee_field")} if vs.get("assignee_field") else {}),
            **({"office_field": vs.get("office_field")} if vs.get("office_field") else {}),
            **({"deputy_field": vs.get("deputy_field")} if vs.get("deputy_field") else {}),
        },
        denied_columns=sec_ctx.hidden_columns,
    )
    cfg = suggested["mapping"]
    wait_col = cfg.get("wait_field") if cfg.get("wait_field") in vis_set else None

    # Compute lightweight Data Quality stats on base rows (NULL / negative / missing object_id / exact duplicates)
    data_quality_summary: dict[str, Any] = {
        "total_filtered_rows": 0,
        "dedup_enabled": dedup_exact,
        "exact_duplicate_rows": 0,
        "null_wait_rows": 0,
        "negative_wait_rows": 0,
        "valid_wait_rows": 0,
        "missing_object_id_rows": 0,
        "ambiguous_case_count": 0,
    }
    if legacy_unit in ("case", "process_type") or ts.get("include_dq_summary"):
        try:
            dq_parts = ["COUNT(*) AS raw_cnt"]
            if wait_col:
                w_expr = sql_numeric_expr(wait_col, col_type_map.get(wait_col))
                dq_parts.extend([
                    f"COUNT(*) FILTER (WHERE ({w_expr}) IS NULL) AS null_w",
                    f"COUNT(*) FILTER (WHERE ({w_expr}) < 0) AS neg_w",
                    f"COUNT(*) FILTER (WHERE ({w_expr}) >= 0) AS valid_w",
                ])
            req_c = cfg.get("request_id_field")
            if req_c and req_c in vis_set:
                dq_parts.append(f'COUNT(*) FILTER (WHERE NULLIF(TRIM(CAST("{req_c}" AS VARCHAR)), \'\') IS NULL) AS miss_obj')
            dq_sql = f"WITH {base_ctes} SELECT {', '.join(dq_parts)} FROM _proc_raw"
            dq_res = warehouse.execute_query(dq_sql, base_params, limit=1)
            if dq_res["rows"]:
                dr = dq_res["rows"][0]
                data_quality_summary["total_filtered_rows"] = int(dr.get("raw_cnt") or 0)
                data_quality_summary["null_wait_rows"] = int(dr.get("null_w") or 0)
                data_quality_summary["negative_wait_rows"] = int(dr.get("neg_w") or 0)
                data_quality_summary["valid_wait_rows"] = int(dr.get("valid_w") or 0)
                data_quality_summary["missing_object_id_rows"] = int(dr.get("miss_obj") or 0)
            if dedup_exact:
                cnt_dedup = warehouse.execute_query(f"WITH {base_ctes} SELECT COUNT(*) AS c FROM _proc_base", base_params, limit=1)["rows"][0]["c"]
                data_quality_summary["exact_duplicate_rows"] = max(0, data_quality_summary["total_filtered_rows"] - int(cnt_dedup or 0))
        except Exception:
            pass

    if legacy_unit in ("case", "process_type"):
        if cfg.get("request_id_field") and cfg.get("request_id_field") in vis_set:
            ct = _detect_col_types(base_ctes, base_params, cols_meta=cols_meta)
            jf = _detect_jalali_flags(
                base_ctes,
                base_params,
                [cfg.get("entered_at_field"), cfg.get("exited_at_field")],
                ct,
            )
            case_cte_sql, case_params = build_canonical_case_cte_sql(
                cfg,
                source_cte="_proc_base",
                col_types=ct,
                jalali_flags=jf,
                scope_by_process=bool(cfg.get("process_field")) or (legacy_unit == "process_type"),
            )
            extra_cte_params = case_params

            if legacy_unit == "process_type":
                # 1 row per process type/name with COUNT(DISTINCT obj_k), step count,
                # in_progress, finished, unknown, total, and comprehensive wait stats
                # across Case-Total vs Step levels!
                extra_cte_sql = (
                    f", {case_cte_sql}, "
                    f"_pt_step_agg AS ("
                    f"  SELECT "
                    f"  e.proc_k AS process_name, "
                    f"  COUNT(*) AS raw_step_count, "
                    f"  AVG(e.wait_v) AS step_avg_wait, "
                    f"  MEDIAN(e.wait_v) AS step_median_wait, "
                    f"  QUANTILE_CONT(e.wait_v, 0.90) AS step_p90_wait, "
                    f"  MIN(e.wait_v) AS step_min_wait, "
                    f"  MAX(e.wait_v) AS step_max_wait, "
                    f"  SUM(e.wait_v) AS step_sum_wait, "
                    f"  COUNT(e.wait_v) AS step_valid_wait_count, "
                    f"  AVG(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_avg_wait, "
                    f"  MEDIAN(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_median_wait, "
                    f"  QUANTILE_CONT(e.wait_v, 0.90) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_p90_wait, "
                    f"  MIN(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_min_wait, "
                    f"  MAX(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_max_wait, "
                    f"  SUM(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_sum_wait, "
                    f"  COUNT(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'in_progress') AS step_ip_valid_wait_count, "
                    f"  AVG(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_avg_wait, "
                    f"  MEDIAN(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_median_wait, "
                    f"  QUANTILE_CONT(e.wait_v, 0.90) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_p90_wait, "
                    f"  MIN(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_min_wait, "
                    f"  MAX(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_max_wait, "
                    f"  SUM(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_sum_wait, "
                    f"  COUNT(e.wait_v) FILTER (WHERE cs.current_status_bucket = 'finished') AS step_fin_valid_wait_count "
                    f"  FROM _case_events e INNER JOIN _case_summary cs ON e.obj_k = cs.obj_k "
                    f"  GROUP BY e.proc_k"
                    f"), "
                    f"_pt_case_agg AS ("
                    f"  SELECT "
                    f"  process_name, "
                    f"  COUNT(DISTINCT obj_k) AS independent_count, "
                    f"  COALESCE(SUM(step_count), 0) AS step_count, "
                    f"  COUNT(*) FILTER (WHERE current_status_bucket = 'in_progress') AS in_progress_count, "
                    f"  COUNT(*) FILTER (WHERE current_status_bucket = 'finished') AS finished_count, "
                    f"  COUNT(*) FILTER (WHERE current_status_bucket = 'unknown') AS unknown_count, "
                    f"  COUNT(*) AS total_count, "
                    f"  COUNT(*) FILTER (WHERE current_status_bucket = 'unknown' OR is_trailing_unknown OR has_parallel_open = 1 OR dup_id_extra_count > 0) AS ambiguous_case_count, "
                    f"  AVG(valid_total_wait) AS case_avg_wait, "
                    f"  MEDIAN(valid_total_wait) AS case_median_wait, "
                    f"  QUANTILE_CONT(valid_total_wait, 0.90) AS case_p90_wait, "
                    f"  MIN(valid_total_wait) AS case_min_wait, "
                    f"  MAX(valid_total_wait) AS case_max_wait, "
                    f"  SUM(valid_total_wait) AS case_sum_wait, "
                    f"  COUNT(valid_total_wait) AS case_valid_wait_count, "
                    f"  AVG(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_avg_wait, "
                    f"  MEDIAN(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_median_wait, "
                    f"  QUANTILE_CONT(valid_total_wait, 0.90) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_p90_wait, "
                    f"  MIN(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_min_wait, "
                    f"  MAX(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_max_wait, "
                    f"  SUM(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_sum_wait, "
                    f"  COUNT(valid_total_wait) FILTER (WHERE current_status_bucket = 'in_progress') AS case_ip_valid_wait_count, "
                    f"  AVG(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_avg_wait, "
                    f"  MEDIAN(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_median_wait, "
                    f"  QUANTILE_CONT(valid_total_wait, 0.90) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_p90_wait, "
                    f"  MIN(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_min_wait, "
                    f"  MAX(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_max_wait, "
                    f"  SUM(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_sum_wait, "
                    f"  COUNT(valid_total_wait) FILTER (WHERE current_status_bucket = 'finished') AS case_fin_valid_wait_count "
                    f"  FROM _case_summary GROUP BY process_name"
                    f"), "
                    f"_tbl_process_types AS ("
                    f"  SELECT "
                    f"  c.process_name, "
                    f"  c.independent_count, "
                    f"  c.step_count, "
                    f"  c.in_progress_count, "
                    f"  c.finished_count, "
                    f"  c.unknown_count, "
                    f"  c.total_count, "
                    f"  c.ambiguous_case_count, "
                )
                use_step_primary = (wait_agg_mode == "step")
                pfx = "s.step_" if use_step_primary else "c.case_"
                extra_cte_sql += (
                    f"  ROUND({pfx}avg_wait, 2) AS avg_wait, "
                    f"  ROUND({pfx}median_wait, 2) AS median_wait, "
                    f"  ROUND({pfx}p90_wait, 2) AS p90_wait, "
                    f"  ROUND({pfx}min_wait, 2) AS min_wait, "
                    f"  ROUND({pfx}max_wait, 2) AS max_wait, "
                    f"  ROUND({pfx}sum_wait, 2) AS sum_wait, "
                    f"  {pfx}valid_wait_count AS valid_wait_count, "
                    f"  ROUND({pfx}ip_avg_wait, 2) AS in_progress_avg_wait, "
                    f"  ROUND({pfx}ip_median_wait, 2) AS in_progress_median_wait, "
                    f"  ROUND({pfx}ip_p90_wait, 2) AS in_progress_p90_wait, "
                    f"  ROUND({pfx}ip_min_wait, 2) AS in_progress_min_wait, "
                    f"  ROUND({pfx}ip_max_wait, 2) AS in_progress_max_wait, "
                    f"  ROUND({pfx}ip_sum_wait, 2) AS in_progress_sum_wait, "
                    f"  {pfx}ip_valid_wait_count AS in_progress_valid_wait_count, "
                    f"  ROUND({pfx}fin_avg_wait, 2) AS finished_avg_wait, "
                    f"  ROUND({pfx}fin_median_wait, 2) AS finished_median_wait, "
                    f"  ROUND({pfx}fin_p90_wait, 2) AS finished_p90_wait, "
                    f"  ROUND({pfx}fin_min_wait, 2) AS finished_min_wait, "
                    f"  ROUND({pfx}fin_max_wait, 2) AS finished_max_wait, "
                    f"  ROUND({pfx}fin_sum_wait, 2) AS finished_sum_wait, "
                    f"  {pfx}fin_valid_wait_count AS finished_valid_wait_count, "
                    f"  ROUND(s.step_avg_wait, 2) AS step_avg_wait, "
                    f"  ROUND(s.step_median_wait, 2) AS step_median_wait, "
                    f"  ROUND(s.step_p90_wait, 2) AS step_p90_wait, "
                    f"  ROUND(s.step_min_wait, 2) AS step_min_wait, "
                    f"  ROUND(s.step_max_wait, 2) AS step_max_wait, "
                    f"  ROUND(s.step_sum_wait, 2) AS step_sum_wait, "
                    f"  s.step_valid_wait_count AS step_valid_wait_count "
                    f"  FROM _pt_case_agg c LEFT JOIN _pt_step_agg s ON c.process_name = s.process_name"
                    f")"
                )
                eff_table_cte = "_tbl_process_types"
                eff_cols = [
                    "process_name",
                    "independent_count",
                    "step_count",
                    "in_progress_count",
                    "finished_count",
                    "unknown_count",
                    "total_count",
                    "ambiguous_case_count",
                    "avg_wait",
                    "median_wait",
                    "p90_wait",
                    "min_wait",
                    "max_wait",
                    "sum_wait",
                    "valid_wait_count",
                    "in_progress_avg_wait",
                    "in_progress_median_wait",
                    "in_progress_p90_wait",
                    "in_progress_min_wait",
                    "in_progress_max_wait",
                    "in_progress_sum_wait",
                    "in_progress_valid_wait_count",
                    "finished_avg_wait",
                    "finished_median_wait",
                    "finished_p90_wait",
                    "finished_min_wait",
                    "finished_max_wait",
                    "finished_sum_wait",
                    "finished_valid_wait_count",
                    "step_avg_wait",
                    "step_median_wait",
                    "step_p90_wait",
                    "step_min_wait",
                    "step_max_wait",
                    "step_sum_wait",
                    "step_valid_wait_count",
                ]
                eff_types = {c: ("VARCHAR" if c == "process_name" else ("BIGINT" if "count" in c else "DOUBLE")) for c in eff_cols}
            else:
                # 'case' / 'process_instance' grain
                extra_cte_sql = (
                    f", {case_cte_sql}, "
                    f"_tbl_cases AS ("
                    f"  SELECT object_id, process_name, current_step, current_status, step_count, "
                    f"  distinct_steps_count, ROUND(total_wait, 2) AS total_wait, "
                    f"  ROUND(avg_wait, 2) AS avg_wait, ROUND(median_wait, 2) AS median_wait, "
                    f"  ROUND(p90_wait, 2) AS p90_wait, ROUND(min_wait, 2) AS min_wait, "
                    f"  ROUND(max_wait, 2) AS max_wait, valid_wait_count, invalid_wait_count, "
                    f"  first_entered_at, last_exited_at, latest_assignee, latest_org_post, "
                    f"  latest_office, latest_deputy, steps_trail, "
                    f"  CASE "
                    f"    WHEN current_status_bucket = 'unknown' THEN 'نامشخص / فاقد وضعیت نهایی' "
                    f"    WHEN has_parallel_open = 1 THEN 'شاخه موازی باز' "
                    f"    WHEN is_trailing_unknown THEN 'گام انتهایی ناقص' "
                    f"    WHEN dup_id_extra_count > 0 THEN 'شناسه تکراری' "
                    f"    ELSE 'سالم' "
                    f"  END AS data_quality_flag "
                    f"  FROM _case_summary"
                    f")"
                )
                eff_table_cte = "_tbl_cases"
                eff_cols = [
                    "object_id",
                    "process_name",
                    "current_step",
                    "current_status",
                    "step_count",
                    "distinct_steps_count",
                    "total_wait",
                    "avg_wait",
                    "median_wait",
                    "p90_wait",
                    "min_wait",
                    "max_wait",
                    "valid_wait_count",
                    "invalid_wait_count",
                    "first_entered_at",
                    "last_exited_at",
                    "latest_assignee",
                    "latest_org_post",
                    "latest_office",
                    "latest_deputy",
                    "steps_trail",
                    "data_quality_flag",
                ]
                eff_types = {
                    "object_id": "VARCHAR",
                    "process_name": "VARCHAR",
                    "current_step": "VARCHAR",
                    "current_status": "VARCHAR",
                    "step_count": "BIGINT",
                    "distinct_steps_count": "BIGINT",
                    "total_wait": "DOUBLE",
                    "avg_wait": "DOUBLE",
                    "median_wait": "DOUBLE",
                    "p90_wait": "DOUBLE",
                    "min_wait": "DOUBLE",
                    "max_wait": "DOUBLE",
                    "valid_wait_count": "BIGINT",
                    "invalid_wait_count": "BIGINT",
                    "first_entered_at": "TIMESTAMPTZ",
                    "last_exited_at": "TIMESTAMPTZ",
                    "latest_assignee": "VARCHAR",
                    "latest_org_post": "VARCHAR",
                    "latest_office": "VARCHAR",
                    "latest_deputy": "VARCHAR",
                    "steps_trail": "VARCHAR",
                    "data_quality_flag": "VARCHAR",
                }
        else:
            legacy_unit = "row"
            canonical_unit = "process_step"
            eff_unit_out = "row"

    # 3b. Apply Computed Columns on top of effective grain CTE
    comp_exprs, comp_types, comp_labels, comp_formats = _build_computed_columns_sql(
        ts.get("computed_columns"),
        set(eff_cols),
        sec_ctx.hidden_columns,
        raw_base_cols=vis_set,
        is_summary_grain=(legacy_unit != "row"),
    )
    if comp_exprs:
        extra_cte_sql += f", _tbl_with_comp AS (SELECT *, {', '.join(comp_exprs)} FROM {eff_table_cte})"
        eff_table_cte = "_tbl_with_comp"
        for cname, ctype in comp_types.items():
            if cname not in eff_cols:
                eff_cols.append(cname)
            eff_types[cname] = ctype

    avail_eff = set(eff_cols)

    # 4. Resolve column selection & ordering
    requested_cols = ts.get("visible_columns") or vs.get("columns") or []
    hidden_cols_cfg = set(ts.get("hidden_columns") or [])
    if legacy_unit == "process_type" and not requested_cols:
        # Build intuitive default Process Type column matrix controlled by wait_stat_metrics & wait_stat_scopes
        metrics_pref = ts.get("wait_stat_metrics") or ["avg", "median", "p90"]
        scopes_pref = ts.get("wait_stat_scopes") or ["all", "in_progress", "finished"]
        metric_suffix_map = {
            "avg": "avg_wait",
            "mean": "avg_wait",
            "median": "median_wait",
            "p90": "p90_wait",
            "min": "min_wait",
            "max": "max_wait",
            "sum": "sum_wait",
            "valid_count": "valid_wait_count",
        }
        default_pt_cols = [
            "process_name",
            "independent_count",
            "step_count",
            "in_progress_count",
            "finished_count",
            "unknown_count",
            "total_count",
        ]
        for sc_name in scopes_pref:
            sc_norm = str(sc_name).strip().lower()
            prefix = "" if sc_norm == "all" else ("in_progress_" if sc_norm == "in_progress" else ("finished_" if sc_norm == "finished" else ""))
            for m_name in metrics_pref:
                suf = metric_suffix_map.get(str(m_name).strip().lower())
                if suf:
                    col_k = f"{prefix}{suf}"
                    if col_k in avail_eff and col_k not in default_pt_cols:
                        default_pt_cols.append(col_k)
        if wait_agg_mode == "both":
            for m_name in metrics_pref:
                suf = metric_suffix_map.get(str(m_name).strip().lower())
                if suf and f"step_{suf}" in avail_eff:
                    default_pt_cols.append(f"step_{suf}")
        for cname in comp_types:
            if cname not in default_pt_cols:
                default_pt_cols.append(cname)
        selected_cols = [c for c in default_pt_cols if c in avail_eff and c not in hidden_cols_cfg]
    else:
        selected_cols = [
            c for c in requested_cols
            if isinstance(c, str) and c in avail_eff and c not in hidden_cols_cfg and is_safe_column_ident(c)
        ]
        if not selected_cols:
            xf = vs.get("x_field")
            yf = vs.get("y_field")
            cand = [c for c in [xf, yf] if isinstance(c, str) and c in avail_eff and c not in hidden_cols_cfg and is_safe_column_ident(c)]
            selected_cols = cand if cand else [c for c in eff_cols if c not in hidden_cols_cfg]

    col_order = ts.get("column_order") or []
    if col_order:
        ordered = [c for c in col_order if c in selected_cols]
        remaining = [c for c in selected_cols if c not in ordered]
        selected_cols = ordered + remaining

    pinned_cols = [c for c in (ts.get("pinned_columns") or []) if c in selected_cols]
    if pinned_cols:
        selected_cols = pinned_cols + [c for c in selected_cols if c not in pinned_cols]

    # 5. Apply table-level search, per-column filters, and Group By path filters
    tbl_where: list[str] = []
    tbl_params: list[Any] = []

    if search and str(search).strip():
        qtxt = f"%{str(search).strip().lower()}%"
        search_targets = selected_cols[:20]
        if search_targets:
            or_parts = [f'LOWER(CAST("{c}" AS VARCHAR)) LIKE ?' for c in search_targets]
            tbl_where.append(f"({' OR '.join(or_parts)})")
            tbl_params.extend([qtxt] * len(or_parts))

    norm_cf_list = _normalize_column_filters(column_filters)
    for cf_item in norm_cf_list:
        if cf_item["field_name"] in sec_ctx.hidden_columns:
            raise PermissionError(f"Access denied to hidden column '{cf_item['field_name']}'")
    if norm_cf_list:
        comp_cf = compile_filters_to_sql(norm_cf_list, available_columns=avail_eff)
        tbl_where.extend(comp_cf["where_clauses"])
        tbl_params.extend(comp_cf["params"])

    raw_group_by = group_by if group_by is not None else (ts.get("default_group_by") or [])
    for rg in raw_group_by:
        if isinstance(rg, str) and rg.strip() in sec_ctx.hidden_columns:
            raise PermissionError(f"Access denied to hidden column '{rg.strip()}'")
    eff_group_by = [
        str(g).strip()
        for g in raw_group_by
        if isinstance(g, str) and str(g).strip() in avail_eff and is_safe_column_ident(str(g).strip())
    ]
    eff_group_path: list[dict[str, Any]] = []
    if isinstance(group_path, list):
        for gp in group_path:
            if isinstance(gp, dict):
                gf = str(gp.get("field") or "").strip()
                if gf and gf in sec_ctx.hidden_columns:
                    raise PermissionError(f"Access denied to hidden column '{gf}'")
                if gf and gf in avail_eff and is_safe_column_ident(gf):
                    gv = gp.get("value")
                    eff_group_path.append({"field": gf, "value": gv})
                    if gv is None:
                        tbl_where.append(f'"{gf}" IS NULL')
                    else:
                        tbl_where.append(f'"{gf}" = ?')
                        tbl_params.append(gv)

    tbl_where_sql = f"WHERE {' AND '.join(tbl_where)}" if tbl_where else ""
    all_params = base_params + extra_cte_params + tbl_params

    eff_sort_specs = _normalize_sort_specs(sort_specs, sort_by, sort_dir, ts, vs)
    for sp in eff_sort_specs:
        if sp["field"] in sec_ctx.hidden_columns:
            raise PermissionError(f"Access denied to hidden column '{sp['field']}'")
    valid_sort_specs = [sp for sp in eff_sort_specs if sp["field"] in avail_eff]

    safe_page = max(1, int(page or 1))
    safe_ps = max(1, min(int(page_size or ts.get("page_size") or vs.get("limit") or 50), 500))
    offset = (safe_page - 1) * safe_ps
    fetch_limit = min(int(export_limit), settings.MAX_QUERY_ROWS) if export_limit else safe_ps
    fetch_offset = 0 if export_limit else offset

    # 6. Branch: Multi-Level Group By Aggregation Mode OR Standard Flat / Leaf Mode
    is_grouped_view = bool(eff_group_by) and len(eff_group_path) < len(eff_group_by)
    active_group_field: Optional[str] = eff_group_by[len(eff_group_path)] if is_grouped_view else None

    num_cols_all = [c for c in selected_cols if _is_numeric_duck_type(eff_types.get(c, ""))][:12]
    summary_footer: dict[str, Any] = {}
    show_totals = ts.get("show_totals_row", ts.get("show_summary_footer", True))

    if is_grouped_view and active_group_field:
        # Compute aggregated rows per group with Count, Sum, Mean, Median, P90, Min, Max
        grp_select = [
            f'"{active_group_field}" AS "{active_group_field}"',
            "COUNT(*) AS record_count",
        ]
        grp_metric_cols: list[str] = []
        for nc in num_cols_all:
            if nc == active_group_field:
                continue
            grp_metric_cols.append(nc)
            grp_select.extend([
                f'ROUND(SUM("{nc}"), 2) AS "{nc}"',
                f'ROUND(SUM("{nc}"), 2) AS "__sum__{nc}"',
                f'ROUND(AVG("{nc}"), 2) AS "__avg__{nc}"',
                f'ROUND(MEDIAN("{nc}"), 2) AS "__median__{nc}"',
                f'ROUND(QUANTILE_CONT("{nc}", 0.90), 2) AS "__p90__{nc}"',
                f'ROUND(MIN("{nc}"), 2) AS "__min__{nc}"',
                f'ROUND(MAX("{nc}"), 2) AS "__max__{nc}"',
                f'COUNT("{nc}") AS "__cnt__{nc}"',
            ])

        cnt_grp_sql = (
            f'WITH {base_ctes}{extra_cte_sql} '
            f'SELECT COUNT(DISTINCT "{active_group_field}") + MAX(CASE WHEN "{active_group_field}" IS NULL THEN 1 ELSE 0 END) AS total_rows '
            f'FROM {eff_table_cte} {tbl_where_sql}'
        )
        cnt_res = warehouse.execute_query(cnt_grp_sql, all_params, limit=1)
        total_rows = int(cnt_res["rows"][0]["total_rows"] or 0) if cnt_res["rows"] else 0

        # Resolve group sort column (can sort by active_group_field, record_count, or any metric / __avg__ / __median__ / __p90__)
        gs_col = str(group_sort_by or (valid_sort_specs[0]["field"] if valid_sort_specs else "record_count")).strip()
        gs_dir = "ASC" if str(group_sort_dir or (valid_sort_specs[0]["dir"] if valid_sort_specs else "DESC")).upper() == "ASC" else "DESC"
        allowed_gs_cols = {active_group_field, "record_count"} | set(grp_metric_cols)
        for nc in grp_metric_cols:
            for pfx in ("__sum__", "__avg__", "__median__", "__p90__", "__min__", "__max__"):
                allowed_gs_cols.add(f"{pfx}{nc}")
        if gs_col not in allowed_gs_cols:
            gs_col = "record_count"
        grp_order_sql = f'ORDER BY "{gs_col}" {gs_dir} NULLS LAST'

        grp_rows_sql = (
            f"WITH {base_ctes}{extra_cte_sql} "
            f'SELECT {", ".join(grp_select)} FROM {eff_table_cte} {tbl_where_sql} '
            f'GROUP BY "{active_group_field}" {grp_order_sql} '
            f"LIMIT {fetch_limit} OFFSET {fetch_offset}"
        )
        raw_grp = warehouse.execute_query(grp_rows_sql, all_params, limit=fetch_limit)

        out_cols = [active_group_field, "record_count"] + grp_metric_cols
        formatted_rows: list[dict[str, Any]] = []
        for gr in raw_grp["rows"]:
            row_obj: dict[str, Any] = {
                active_group_field: gr.get(active_group_field),
                "record_count": int(gr.get("record_count") or 0),
                "__is_group_row": True,
                "__group_field": active_group_field,
                "__group_value": gr.get(active_group_field),
                "__group_level": len(eff_group_path),
                "__has_children": True,
                "__group_metrics": {},
            }
            for nc in grp_metric_cols:
                row_obj[nc] = gr.get(nc)
                row_obj["__group_metrics"][nc] = {
                    "sum": gr.get(f"__sum__{nc}"),
                    "avg": gr.get(f"__avg__{nc}"),
                    "median": gr.get(f"__median__{nc}"),
                    "p90": gr.get(f"__p90__{nc}"),
                    "min": gr.get(f"__min__{nc}"),
                    "max": gr.get(f"__max__{nc}"),
                    "count": int(gr.get(f"__cnt__{nc}") or 0),
                }
            formatted_rows.append(row_obj)

        vis_cols, vis_rows = apply_cls_and_masking(out_cols, formatted_rows, sec_ctx)
        # Re-attach hidden internal group metadata only (safe, already masked on display cols)
        for idx_r, vr in enumerate(vis_rows):
            src_r = formatted_rows[idx_r]
            for meta_k in ("__is_group_row", "__group_field", "__group_value", "__group_level", "__has_children", "__group_metrics"):
                vr[meta_k] = src_r[meta_k]
    else:
        # Combined single-pass total_rows + summary footer aggregation to minimize DuckDB scans at 300k..1M scale
        cnt_tot_parts = ["COUNT(*) AS total_rows"]
        num_cols_pre = [c for c in selected_cols if _is_numeric_duck_type(eff_types.get(c, ""))][:10]
        include_pct_footer = bool(ts.get("include_footer_percentiles", legacy_unit == "process_type"))
        if show_totals and num_cols_pre:
            for nc in num_cols_pre:
                cnt_tot_parts.extend([
                    f'SUM("{nc}") AS "__sum__{nc}"',
                    f'AVG("{nc}") AS "__avg__{nc}"',
                    f'MIN("{nc}") AS "__min__{nc}"',
                    f'MAX("{nc}") AS "__max__{nc}"',
                    f'COUNT("{nc}") AS "__cnt__{nc}"',
                ])
                if include_pct_footer:
                    cnt_tot_parts.extend([
                        f'MEDIAN("{nc}") AS "__med__{nc}"',
                        f'QUANTILE_CONT("{nc}", 0.90) AS "__p90__{nc}"',
                    ])

        cnt_sql = f"WITH {base_ctes}{extra_cte_sql} SELECT {', '.join(cnt_tot_parts)} FROM {eff_table_cte} {tbl_where_sql}"
        cnt_res = warehouse.execute_query(cnt_sql, all_params, limit=1)
        tot_r = cnt_res["rows"][0] if cnt_res["rows"] else {}
        total_rows = int(tot_r.get("total_rows") or 0)

        if valid_sort_specs:
            order_sql = "ORDER BY " + ", ".join(
                f'"{sp["field"]}" {sp["dir"]} NULLS {sp["nulls"]}' for sp in valid_sort_specs
            )
        elif legacy_unit == "process_type" and "independent_count" in avail_eff:
            order_sql = "ORDER BY independent_count DESC NULLS LAST"
        elif legacy_unit == "case" and "total_wait" in avail_eff:
            order_sql = "ORDER BY total_wait DESC NULLS LAST"
        elif "id" in avail_eff:
            order_sql = 'ORDER BY "id" DESC NULLS LAST'
        else:
            order_sql = ""

        proj_cols_sql = ", ".join(f'"{c}"' for c in selected_cols)
        rows_sql = (
            f"WITH {base_ctes}{extra_cte_sql} "
            f"SELECT {proj_cols_sql} FROM {eff_table_cte} {tbl_where_sql} {order_sql} "
            f"LIMIT {fetch_limit} OFFSET {fetch_offset}"
        )
        raw_res = warehouse.execute_query(rows_sql, all_params, limit=fetch_limit)
        vis_cols, vis_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], sec_ctx)

        if show_totals and total_rows > 0:
            for nc in vis_cols:
                if f"__sum__{nc}" in tot_r:
                    sv = tot_r.get(f"__sum__{nc}")
                    av = tot_r.get(f"__avg__{nc}")
                    mv = tot_r.get(f"__med__{nc}")
                    pv = tot_r.get(f"__p90__{nc}")
                    mnv = tot_r.get(f"__min__{nc}")
                    mxv = tot_r.get(f"__max__{nc}")
                    summary_footer[nc] = {
                        "sum": round(float(sv), 2) if sv is not None else None,
                        "avg": round(float(av), 2) if av is not None else None,
                        "median": round(float(mv), 2) if mv is not None else None,
                        "p90": round(float(pv), 2) if pv is not None else None,
                        "min": round(float(mnv), 2) if mnv is not None else None,
                        "max": round(float(mxv), 2) if mxv is not None else None,
                        "count": int(tot_r.get(f"__cnt__{nc}") or 0),
                    }

    # 8. Summary footer aggregations when in grouped mode (across ALL matching underlying rows)
    num_cols_footer = [c for c in vis_cols if _is_numeric_duck_type(eff_types.get(c, "")) or c == "record_count"][:12]
    if is_grouped_view and show_totals and num_cols_footer and total_rows > 0:
        agg_parts: list[str] = []
        for nc in num_cols_footer:
            if nc == "record_count":
                continue
            agg_parts.extend([
                f'SUM("{nc}") AS "__sum__{nc}"',
                f'AVG("{nc}") AS "__avg__{nc}"',
                f'MIN("{nc}") AS "__min__{nc}"',
                f'MAX("{nc}") AS "__max__{nc}"',
                f'COUNT("{nc}") AS "__cnt__{nc}"',
            ])
        if agg_parts:
            tot_sql = f"WITH {base_ctes}{extra_cte_sql} SELECT {', '.join(agg_parts)} FROM {eff_table_cte} {tbl_where_sql}"
            try:
                tot_r = warehouse.execute_query(tot_sql, all_params, limit=1)["rows"][0]
                for nc in num_cols_footer:
                    if nc == "record_count":
                        continue
                    sv = tot_r.get(f"__sum__{nc}")
                    av = tot_r.get(f"__avg__{nc}")
                    mnv = tot_r.get(f"__min__{nc}")
                    mxv = tot_r.get(f"__max__{nc}")
                    summary_footer[nc] = {
                        "sum": round(float(sv), 2) if sv is not None else None,
                        "avg": round(float(av), 2) if av is not None else None,
                        "min": round(float(mnv), 2) if mnv is not None else None,
                        "max": round(float(mxv), 2) if mxv is not None else None,
                        "count": int(tot_r.get(f"__cnt__{nc}") or 0),
                    }
            except Exception:
                pass

    # 9. Resolve custom column labels, widths, alignments, formats
    overrides: dict[str, str] = {}
    if isinstance(label_overrides, dict):
        if isinstance(label_overrides.get("columns"), dict):
            overrides.update({str(k): str(v) for k, v in label_overrides["columns"].items() if str(v).strip()})
        for k, v in label_overrides.items():
            if k not in ("title", "subtitle", "x_axis", "y_axis", "series", "columns", "categories", "values") and isinstance(v, str) and v.strip():
                overrides.setdefault(str(k), v.strip())
    ts_col_labels = ts.get("column_labels") if isinstance(ts.get("column_labels"), dict) else {}
    overrides.update({str(k): str(v) for k, v in ts_col_labels.items() if str(v).strip()})

    col_widths = ts.get("column_widths") if isinstance(ts.get("column_widths"), dict) else {}
    col_alignments = ts.get("column_alignments") if isinstance(ts.get("column_alignments"), dict) else {}
    col_formats = {
        **comp_formats,
        **(ts.get("column_formats") if isinstance(ts.get("column_formats"), dict) else {}),
    }

    columns_meta = []
    resolved_labels_map: dict[str, str] = {}
    for c in vis_cols:
        if c == "record_count":
            col_label = overrides.get(c) or "تعداد رکورد"
        elif c in comp_labels:
            col_label = overrides.get(c) or comp_labels[c]
        elif legacy_unit == "process_type":
            base_lbl = DEFAULT_PROCESS_TYPE_LABELS_FA.get(c)
            if base_lbl and wait_agg_mode == "step" and not c.startswith("step_") and "wait" in c:
                base_lbl = f"{base_lbl} — سطح گام"
            elif base_lbl and wait_agg_mode == "case_total" and not c.startswith("step_") and "wait" in c:
                base_lbl = f"{base_lbl} — انتظار تجمیعی پرونده"
            col_label = overrides.get(c) or base_lbl or c
        elif legacy_unit == "case":
            col_label = overrides.get(c) or DEFAULT_CASE_LABELS_FA.get(c) or c
        else:
            col_label = overrides.get(c) or c

        resolved_labels_map[c] = col_label
        is_num = _is_numeric_duck_type(eff_types.get(c, "")) or c == "record_count"
        columns_meta.append(
            {
                "name": c,
                "label": col_label,
                "type": "BIGINT" if c == "record_count" else eff_types.get(c, "VARCHAR"),
                "is_numeric": is_num,
                "pinned": c in pinned_cols,
                "width": col_widths.get(c),
                "alignment": col_alignments.get(c) or ("end" if is_num else "start"),
                "format": col_formats.get(c),
            }
        )

    total_pages = max(1, (total_rows + safe_ps - 1) // safe_ps)
    return {
        "columns": vis_cols,
        "columns_meta": columns_meta,
        "column_labels": resolved_labels_map,
        "column_types": {c: ("BIGINT" if c == "record_count" else eff_types.get(c, "VARCHAR")) for c in vis_cols},
        "pinned_columns": pinned_cols,
        "column_widths": col_widths,
        "column_alignments": col_alignments,
        "column_formats": col_formats,
        "rows": vis_rows,
        "row_count": len(vis_rows),
        "total_rows": total_rows,
        "page": safe_page,
        "page_size": safe_ps,
        "total_pages": total_pages,
        "analysis_unit": eff_unit_out,
        "canonical_analysis_unit": canonical_unit,
        "wait_aggregation_mode": wait_agg_mode,
        "sort_specs": valid_sort_specs,
        "is_grouped": is_grouped_view,
        "group_by": eff_group_by,
        "active_group_field": active_group_field,
        "group_path": eff_group_path,
        "group_level": len(eff_group_path) if is_grouped_view else None,
        "has_more_group_levels": is_grouped_view and (len(eff_group_path) + 1 < len(eff_group_by)),
        "summary_footer": summary_footer,
        "data_quality_summary": data_quality_summary,
        "execution_ms": round((time.perf_counter() - t0) * 1000, 3),
    }
