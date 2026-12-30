"""Advanced Server-Side Enterprise Data Table Engine (Parts 2, 3, 6, 7, 9).

- Zero hardcoded 'value' column assumptions.
- Supports true server-side pagination, multi-column search, per-column filters, sorting,
  column order/visibility, conditional/numeric/Jalali metadata, summary footer totals,
  and 'row' vs canonical 'case' analysis_unit switching.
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
from app.engines.filter_engine import compile_filters_to_sql
from app.engines.process_contract import (
    _detect_col_types,
    _detect_jalali_flags,
    build_canonical_case_cte_sql,
    suggest_canonical_mapping,
)
from app.engines.warehouse import warehouse
from app.models.data import Dataset
from app.models.identity import User

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _is_numeric_duck_type(dtype: str) -> bool:
    up = (dtype or "").upper()
    return any(tok in up for tok in ("INT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL", "HUGEINT", "BIGINT"))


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
    search: Optional[str] = None,
    column_filters: Optional[dict[str, Any]] = None,
    export_limit: Optional[int] = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    if not dataset or not IDENT_RE.match(dataset.warehouse_table or ""):
        raise ValueError("Invalid dataset or warehouse table")

    ts = dict(table_settings or {})
    vs = dict(visual_spec or {})
    eff_unit = str(analysis_unit or ts.get("analysis_unit") or vs.get("analysis_unit") or "row").strip().lower()
    if eff_unit in ("case", "object", "request", "process_case"):
        eff_unit = "case"
    else:
        eff_unit = "row"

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

    compiled = compile_filters_to_sql(eff_filters, available_columns=vis_set, composite_filter=eff_comp)
    base_where_sql = f"WHERE {' AND '.join(compiled['where_clauses'])}" if compiled["where_clauses"] else ""
    base_ctes = f"_tbl_sec AS ({sub_sql}), _proc_base AS (SELECT * FROM _tbl_sec {base_where_sql})"
    base_params = list(sub_params) + list(compiled["params"])

    # 3. Switch between Row-level view vs Canonical Case-level view
    eff_table_cte = "_proc_base"
    eff_cols: list[str] = list(visible_cols)
    eff_types: dict[str, str] = dict(col_type_map)
    extra_cte_sql = ""
    extra_cte_params: list[Any] = []

    if eff_unit == "case":
        suggested = suggest_canonical_mapping(
            [{"name": c} for c in visible_cols],
            existing_mapping={
                **(vs.get("process_mapping") or {}),
                **({"request_id_field": ts.get("case_id_field")} if ts.get("case_id_field") else {}),
                **({"request_id_field": vs.get("case_id_field")} if vs.get("case_id_field") else {}),
            },
            denied_columns=sec_ctx.hidden_columns,
        )
        cfg = suggested["mapping"]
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
                scope_by_process=bool(cfg.get("process_field")),
            )
            extra_cte_sql = (
                f", {case_cte_sql}, "
                f"_tbl_cases AS ("
                f"  SELECT object_id, process_name, current_step, current_status, step_count, "
                f"  distinct_steps_count, ROUND(total_wait, 2) AS total_wait, "
                f"  ROUND(avg_wait, 2) AS avg_wait, ROUND(max_wait, 2) AS max_wait, "
                f"  first_entered_at, last_exited_at, latest_assignee, latest_org_post, "
                f"  latest_office, latest_deputy, steps_trail "
                f"  FROM _case_summary"
                f")"
            )
            extra_cte_params = case_params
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
                "max_wait",
                "first_entered_at",
                "last_exited_at",
                "latest_assignee",
                "latest_org_post",
                "latest_office",
                "latest_deputy",
                "steps_trail",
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
                "max_wait": "DOUBLE",
                "first_entered_at": "TIMESTAMPTZ",
                "last_exited_at": "TIMESTAMPTZ",
                "latest_assignee": "VARCHAR",
                "latest_org_post": "VARCHAR",
                "latest_office": "VARCHAR",
                "latest_deputy": "VARCHAR",
                "steps_trail": "VARCHAR",
            }
        else:
            # Fallback safely if dataset has no object_id column
            eff_unit = "row"

    avail_eff = set(eff_cols)

    # 4. Resolve column selection & ordering (explicit visible_columns / visual_spec.columns -> all visible)
    requested_cols = (
        ts.get("visible_columns")
        or vs.get("columns")
        or []
    )
    selected_cols = [c for c in requested_cols if isinstance(c, str) and c in avail_eff and is_safe_column_ident(c)]
    if not selected_cols:
        # Also honor explicit x_field + y_field if set as minimal widget config without columns list
        xf = vs.get("x_field")
        yf = vs.get("y_field")
        cand = [c for c in [xf, yf] if isinstance(c, str) and c in avail_eff and is_safe_column_ident(c)]
        selected_cols = cand if cand else list(eff_cols)

    col_order = ts.get("column_order") or []
    if col_order:
        ordered = [c for c in col_order if c in selected_cols]
        remaining = [c for c in selected_cols if c not in ordered]
        selected_cols = ordered + remaining

    # 5. Apply table-level search & per-column filters safely
    tbl_where: list[str] = []
    tbl_params: list[Any] = []

    if search and str(search).strip():
        qtxt = f"%{str(search).strip().lower()}%"
        search_targets = selected_cols[:18]
        if search_targets:
            or_parts = [f'LOWER(CAST("{c}" AS VARCHAR)) LIKE ?' for c in search_targets]
            tbl_where.append(f"({' OR '.join(or_parts)})")
            tbl_params.extend([qtxt] * len(or_parts))

    if isinstance(column_filters, dict):
        for cf_col, cf_val in column_filters.items():
            if not is_safe_column_ident(cf_col) or cf_col not in avail_eff:
                continue
            if cf_val is None or cf_val == "" or (isinstance(cf_val, list) and not cf_val):
                continue
            if isinstance(cf_val, dict):
                op = str(cf_val.get("operator") or "contains").lower()
                val = cf_val.get("value")
                comp_cf = compile_filters_to_sql(
                    [{"field_name": cf_col, "operator": op, "value": val, "is_active": True}],
                    available_columns=avail_eff,
                )
                tbl_where.extend(comp_cf["where_clauses"])
                tbl_params.extend(comp_cf["params"])
            elif isinstance(cf_val, list):
                ph = ", ".join(["?"] * len(cf_val))
                tbl_where.append(f'CAST("{cf_col}" AS VARCHAR) IN ({ph})')
                tbl_params.extend([str(v) for v in cf_val])
            else:
                tbl_where.append(f'LOWER(CAST("{cf_col}" AS VARCHAR)) LIKE ?')
                tbl_params.append(f"%{str(cf_val).strip().lower()}%")

    tbl_where_sql = f"WHERE {' AND '.join(tbl_where)}" if tbl_where else ""
    all_params = base_params + extra_cte_params + tbl_params

    # 6. Total row count
    cnt_sql = f"WITH {base_ctes}{extra_cte_sql} SELECT COUNT(*) AS total_rows FROM {eff_table_cte} {tbl_where_sql}"
    cnt_res = warehouse.execute_query(cnt_sql, all_params, limit=1)
    total_rows = int(cnt_res["rows"][0]["total_rows"]) if cnt_res["rows"] else 0

    # 7. Pagination & Sorting
    eff_sort_col = sort_by or ts.get("sort_by") or vs.get("sort_by") or vs.get("order_by")
    eff_sort_dir = "ASC" if str(sort_dir or ts.get("sort_dir") or vs.get("sort_dir") or "DESC").upper() == "ASC" else "DESC"
    if eff_sort_col and is_safe_column_ident(str(eff_sort_col)) and str(eff_sort_col) in avail_eff:
        order_sql = f'ORDER BY "{eff_sort_col}" {eff_sort_dir} NULLS LAST'
    elif eff_unit == "case" and "total_wait" in avail_eff:
        order_sql = "ORDER BY total_wait DESC NULLS LAST"
    elif "id" in avail_eff:
        order_sql = 'ORDER BY "id" DESC NULLS LAST'
    else:
        order_sql = ""

    safe_page = max(1, int(page or 1))
    safe_ps = max(1, min(int(page_size or ts.get("page_size") or vs.get("limit") or 50), 500))
    offset = (safe_page - 1) * safe_ps
    fetch_limit = min(int(export_limit), settings.MAX_QUERY_ROWS) if export_limit else safe_ps
    fetch_offset = 0 if export_limit else offset

    proj_cols_sql = ", ".join(f'"{c}"' for c in selected_cols)
    rows_sql = (
        f"WITH {base_ctes}{extra_cte_sql} "
        f"SELECT {proj_cols_sql} FROM {eff_table_cte} {tbl_where_sql} {order_sql} "
        f"LIMIT {fetch_limit} OFFSET {fetch_offset}"
    )
    raw_res = warehouse.execute_query(rows_sql, all_params, limit=fetch_limit)
    vis_cols, vis_rows = apply_cls_and_masking(raw_res["columns"], raw_res["rows"], sec_ctx)

    # 8. Summary footer aggregations across ALL matching rows (when numeric columns exist & enabled)
    summary_footer: dict[str, Any] = {}
    show_totals = ts.get("show_totals_row", True)
    num_cols = [c for c in vis_cols if _is_numeric_duck_type(eff_types.get(c, ""))][:10]
    if show_totals and num_cols and total_rows > 0:
        agg_parts: list[str] = []
        for nc in num_cols:
            agg_parts.append(f'SUM("{nc}") AS "__sum__{nc}"')
            agg_parts.append(f'AVG("{nc}") AS "__avg__{nc}"')
        tot_sql = f"WITH {base_ctes}{extra_cte_sql} SELECT {', '.join(agg_parts)} FROM {eff_table_cte} {tbl_where_sql}"
        try:
            tot_r = warehouse.execute_query(tot_sql, all_params, limit=1)["rows"][0]
            for nc in num_cols:
                sv = tot_r.get(f"__sum__{nc}")
                av = tot_r.get(f"__avg__{nc}")
                summary_footer[nc] = {
                    "sum": round(float(sv), 2) if sv is not None else None,
                    "avg": round(float(av), 2) if av is not None else None,
                }
        except Exception:
            pass

    # 9. Resolve custom column labels (Part 7: label_overrides -> default column names / Persian canonical names)
    default_case_labels = {
        "object_id": "شناسه درخواست",
        "process_name": "نام فرایند",
        "current_step": "گام فعلی",
        "current_status": "وضعیت فعلی پرونده",
        "step_count": "تعداد گام‌ها",
        "distinct_steps_count": "گام‌های متمایز",
        "total_wait": "مجموع زمان انتظار",
        "avg_wait": "میانگین زمان انتظار",
        "max_wait": "بیشینه زمان انتظار",
        "first_entered_at": "اولین زمان ورود",
        "last_exited_at": "آخرین زمان خروج",
        "latest_assignee": "آخرین اقدام‌کننده",
        "latest_org_post": "آخرین پست سازمانی",
        "latest_office": "دفتر محل خدمت",
        "latest_deputy": "معاونت محل خدمت",
        "steps_trail": "مسیر طی‌شده",
    }
    overrides: dict[str, str] = {}
    if isinstance(label_overrides, dict):
        if isinstance(label_overrides.get("columns"), dict):
            overrides.update({str(k): str(v) for k, v in label_overrides["columns"].items() if str(v).strip()})
        for k, v in label_overrides.items():
            if k not in ("title", "subtitle", "x_axis", "y_axis", "series", "columns", "categories", "values") and isinstance(v, str) and v.strip():
                overrides.setdefault(str(k), v.strip())
    ts_col_labels = ts.get("column_labels") if isinstance(ts.get("column_labels"), dict) else {}
    overrides.update({str(k): str(v) for k, v in ts_col_labels.items() if str(v).strip()})

    columns_meta = []
    for c in vis_cols:
        col_label = overrides.get(c) or (default_case_labels.get(c) if eff_unit == "case" else None) or c
        columns_meta.append(
            {
                "name": c,
                "label": col_label,
                "type": eff_types.get(c, "VARCHAR"),
                "is_numeric": _is_numeric_duck_type(eff_types.get(c, "")),
                "pinned": c in (ts.get("pinned_columns") or []),
            }
        )

    total_pages = max(1, (total_rows + safe_ps - 1) // safe_ps)
    return {
        "columns": vis_cols,
        "columns_meta": columns_meta,
        "rows": vis_rows,
        "row_count": len(vis_rows),
        "total_rows": total_rows,
        "page": safe_page,
        "page_size": safe_ps,
        "total_pages": total_pages,
        "analysis_unit": eff_unit,
        "summary_footer": summary_footer,
        "execution_ms": round((time.perf_counter() - t0) * 1000, 3),
    }
