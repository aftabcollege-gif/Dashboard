"""DuckDB SQL-backed BPMN multi-process discovery, bottleneck aggregation, and cartable/edge/trace drill-down.

Executes directly inside DuckDB over 100% of matching rows (400k–1M+ rows in sub-second/low-second time)
using the unified semantic & KPI contract (`process_contract.py`), while preserving full tenant isolation,
RBAC, RLS, CLS column hiding, and dynamic data masking (including search-oracle prevention).
"""
from __future__ import annotations

import time
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.rls_cls import DataSecurityContext, apply_cls_and_masking, is_safe_column_ident
from app.engines.bottleneck_rules import load_active_bottleneck_rule, score_steps_with_rule
from app.engines.process_contract import (
    DATA_DICTIONARY_VERSION,
    KPI_FORMULA_VERSION,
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
from app.models.intelligence import BpmnLayoutConfig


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


def resolve_effective_bpmn_config(
    visual_spec: dict[str, Any],
    viz_config: dict[str, Any] | None,
    avail_cols: list[str],
    cols_meta: list[dict[str, Any]] | None = None,
    field_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    avail_set = set(avail_cols)
    cols_info = [{"name": c, "label": c} for c in avail_cols]
    if cols_meta:
        meta_map = {m.get("column_name"): m for m in cols_meta if m.get("column_name")}
        cols_info = [
            {"name": c, "label": str((meta_map.get(c) or {}).get("display_name") or c)}
            for c in avail_cols
        ]

    viz_bpmn = dict((viz_config or {}).get("bpmn_config") or {})
    spec_bpmn = dict((visual_spec or {}).get("bpmn_config") or {})
    overrides = dict(field_overrides or {})

    # Sync legacy/canonical aliases before suggestion
    pre_merged = {**viz_bpmn, **spec_bpmn, **{k: v for k, v in overrides.items() if v is not None}}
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

    merged: dict[str, Any] = {**inferred, **viz_bpmn, **spec_bpmn}
    for k, v in overrides.items():
        if v is None:
            continue
        merged[k] = v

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
    )
    for fk in field_keys:
        val = merged.get(fk)
        if not val or val not in avail_set or not is_safe_column_ident(str(val)):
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

    # Auto-heal legacy saved widgets where process_field or step_field collided with assignee_field
    if not (field_overrides and field_overrides.get("assignee_field")):
        if merged.get("assignee_field") and merged.get("assignee_field") in (
            merged.get("process_field"),
            merged.get("step_field"),
        ):
            inf_assg = inferred.get("assignee_field")
            merged["assignee_field"] = inf_assg if (inf_assg and inf_assg in avail_set) else None

    if not merged.get("step_field"):
        xf = visual_spec.get("x_field") or visual_spec.get("dimension")
        if xf and xf in avail_set and is_safe_column_ident(str(xf)):
            merged["step_field"] = xf
        elif avail_cols:
            merged["step_field"] = avail_cols[0]

    if not merged.get("wait_field"):
        yf = visual_spec.get("y_field") or visual_spec.get("measure")
        if yf and yf != "*" and yf in avail_set and is_safe_column_ident(str(yf)) and yf != merged.get("step_field"):
            merged["wait_field"] = yf

    merged.setdefault("wait_unit", "hours")
    merged.setdefault("standard_unit", merged.get("wait_unit") or "hours")
    merged.setdefault("display_unit", "hours")
    merged.setdefault("heatmap_enabled", True)
    merged.setdefault("heatmap_metric", "avg_wait" if merged.get("wait_field") else "pending_count")
    merged["mapping_diagnostics"] = {
        "version": suggestion["version"],
        "warnings": suggestion["warnings"],
        "conflicts": suggestion["conflicts"],
        "requires_confirmation": suggestion["requires_confirmation"],
        "is_confirmed": suggestion["is_confirmed"],
    }
    return merged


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

    raw_cfg = resolve_effective_bpmn_config(visual_spec, viz_config, avail_cols, cols_meta, field_overrides)
    cfg = _sanitize_cfg_for_cls(raw_cfg, denied_cols)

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

    # 2) Multi-process discovery over 100% of rows
    processes: list[dict[str, Any]] = []
    if proc_col and step_col:
        norm_proc_col_sql = _sql_norm_col(proc_col)
        norm_step_col_sql = _sql_norm_col(step_col)
        proc_sql = (
            f"WITH {base_ctes} "
            f"SELECT {norm_proc_col_sql} AS process_name, "
            f"COUNT(*) AS total_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"COUNT(DISTINCT {norm_step_col_sql}) AS step_count, "
            f"ROUND(AVG({wait_expr}), 1) AS avg_wait_hours "
            f"FROM _base "
            f"WHERE {norm_proc_col_sql} != '' "
            f"GROUP BY 1 "
            f"ORDER BY total_count DESC "
            f"LIMIT 200"
        )
        proc_res = warehouse.execute_query(proc_sql, base_params)
        for pr in proc_res["rows"]:
            pname = str(pr.get("process_name") or "").strip()
            if not pname:
                continue
            processes.append(
                {
                    "process_name": pname,
                    "total_count": _safe_int(pr.get("total_count")),
                    "pending_count": _safe_int(pr.get("pending_count")),
                    "step_count": _safe_int(pr.get("step_count")),
                    "avg_wait_hours": _safe_float(pr.get("avg_wait_hours"), default=0.0) or 0.0,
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
            "total_source_rows": total_source_rows,
            "active_source_rows": active_source_rows,
            "sampled_raw_rows": len(masked_rows),
            "processes": processes,
            "active_process": active_process,
            "mapping": cfg,
            "available_columns": vis_cols,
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

    raw_cfg = resolve_effective_bpmn_config(visual_spec, viz_config, avail_cols, cols_meta, field_overrides)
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

    # 1b) SQL-aggregated Timeline buckets (supports ISO, TIMESTAMPTZ, and Jalali strings via sql_timestamp_expr!)
    timeline: list[dict[str, Any]] = []
    if entered_col:
        try:
            tl_res = warehouse.execute_query(
                f"WITH {step_cte} "
                f"SELECT STRFTIME(DATE_TRUNC('month', {ent_ts_expr}), '%Y-%m') AS period, "
                f"COUNT(*) AS total_count, "
                f"SUM({pending_expr}) AS pending_count, "
                f"ROUND(AVG({wait_expr}), 1) AS avg_wait_hours, "
                f"SUM({overdue_expr}) AS overdue_count "
                f"FROM _step_rows "
                f"WHERE {ent_ts_expr} IS NOT NULL "
                f"GROUP BY 1 ORDER BY 1 ASC LIMIT 60",
                step_params,
                limit=60,
            )
            for tr in tl_res["rows"]:
                if tr.get("period"):
                    timeline.append(
                        {
                            "period": str(tr["period"]),
                            "total_count": _safe_int(tr.get("total_count")),
                            "pending_count": _safe_int(tr.get("pending_count")),
                            "avg_wait_hours": _safe_float(tr.get("avg_wait_hours"), default=0.0) or 0.0,
                            "overdue_count": _safe_int(tr.get("overdue_count")),
                        }
                    )
        except Exception:
            timeline = []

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
        "assignees": assignees,
        "items": items,
        "object_trace": items if object_id else [],
        "total_items": total_items,
        "limit": safe_limit,
        "offset": safe_offset,
        "execution_ms": round((time.perf_counter() - t0) * 1000, 3),
    }
