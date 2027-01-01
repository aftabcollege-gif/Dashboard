"""18-KPI Process Mining, Conformance Checking, Step Mapping & Dynamic Bottleneck AST Engine."""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.permissions import permission_resolver
from app.core.rls_cls import (
    apply_cls_and_masking,
    build_data_security_context,
    build_security_cte_sql,
    build_security_projection_and_where,
)
from app.core.security import decrypt_secret
from app.core.tenant import get_data_source_for_org
from app.core.validation import (
    normalize_persian_text,
    parse_flexible_date,
    safe_eval_arithmetic_ast,
    validate_formula_ast_only,
)
from app.engines.bottleneck_rules import (
    load_active_bottleneck_rule,
    score_steps_with_rule,
)
from app.engines.connectors import DataConnectorEngine, sql_dialect_for_source, validate_readonly_sql
from app.engines.process_contract import (
    DATA_DICTIONARY_VERSION,
    KPI_FORMULA_VERSION,
    compute_event_object_trace_analytics,
    is_finished_status_text,
    parse_persian_float,
    sql_norm_col,
    sql_numeric_expr,
    sql_status_bucket_expr,
    sql_timestamp_expr,
    suggest_canonical_mapping,
)
from app.engines.warehouse import sanitize_identifier, warehouse
from app.models.data import DataSource, DataSourceCredential, Dataset
from app.models.identity import User
from app.models.process_bpm import (
    AnalyticalAnnotationLayer,
    ProcessActivity,
    ProcessActivityMapping,
    ProcessAnalysisSnapshot,
    ProcessBottleneckResult,
    ProcessBottleneckRule,
    ProcessDatasetLink,
    ProcessDefinition,
    ProcessDeviation,
    ProcessFlow,
    ProcessImprovementSuggestion,
    ProcessInstance,
    ProcessInstanceEvent,
    ProcessMappingReview,
    ProcessVersion,
)

BOTTLENECK_ALLOWED_VARS = {
    "avg_wait",
    "median_wait",
    "p90_wait",
    "max_wait",
    "avg_processing",
    "cycle_time",
    "lead_time",
    "pending_count",
    "completed_count",
    "volume_count",
    "overdue_count",
    "sla_breach_pct",
    "sla_compliance_pct",
    "rework_rate",
    "loop_count",
    "handoff_count",
    "flow_share",
}

DEFAULT_BOTTLENECK_FORMULA = (
    "0.30 * min(100, avg_wait * 2.5) + "
    "0.15 * min(100, p90_wait * 1.5) + "
    "0.25 * sla_breach_pct + "
    "0.15 * min(100, rework_rate * 2.0) + "
    "0.15 * flow_share"
)

ALL_18_KPI_KEYS = [
    "volume_count",
    "pending_count",
    "completed_count",
    "avg_wait_hours",
    "median_wait_hours",
    "p90_wait_hours",
    "max_wait_hours",
    "avg_processing_hours",
    "cycle_time_hours",
    "lead_time_hours",
    "sla_target_hours",
    "sla_compliance_pct",
    "sla_breach_pct",
    "rework_rate_pct",
    "loop_count",
    "handoff_count",
    "flow_share_pct",
    "bottleneck_score",
]


def _token_similarity(a: str, b: str) -> float:
    na = normalize_persian_text(a).lower()
    nb = normalize_persian_text(b).lower()
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.88
    ta = set(re.findall(r"[\w\u0600-\u06FF]+", na))
    tb = set(re.findall(r"[\w\u0600-\u06FF]+", nb))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return round(inter / max(1, union), 3)


def _sql_norm_col(col: str) -> str:
    return sql_norm_col(col)


def _sql_num_expr(col: str, col_type: Optional[str] = None) -> str:
    return sql_numeric_expr(col, col_type)


def _sql_ts_expr(col: str, col_type: Optional[str] = None) -> str:
    return sql_timestamp_expr(col, col_type)


def _decrypt_ds_creds(db: Session, data_source_id: str) -> dict[str, Any]:
    cred = (
        db.query(DataSourceCredential)
        .filter(DataSourceCredential.data_source_id == data_source_id)
        .first()
    )
    if not cred or not cred.encrypted_payload:
        return {}
    try:
        loaded = json.loads(decrypt_secret(cred.encrypted_payload))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def _extract_external_db_df(
    db: Session,
    *,
    user: User,
    data_source_id: str,
    table_or_query: str,
    max_rows: int = 25000,
):
    src = get_data_source_for_org(db, data_source_id, user.organization_id)
    if not permission_resolver.resolve(db, user, "data_source", src.id, "view").allowed:
        raise PermissionError("دسترسی مشاهده این پایگاه‌داده مجاز نیست.")
    if not permission_resolver.resolve(db, user, "data_source", src.id, "execute_query").allowed:
        raise PermissionError("دسترسی اجرای کوئری روی این پایگاه‌داده مجاز نیست.")

    creds = _decrypt_ds_creds(db, src.id)
    raw_tq = (table_or_query or "").strip()
    if not raw_tq:
        raise ValueError("برای حالت آنلاین، انتخاب نام جدول یا نوشتن کوئری خواندنی (SELECT) الزامی است.")

    st = (src.source_type or "").lower()
    dialect = sql_dialect_for_source(st)
    is_sql = bool(re.match(r"^\s*(SELECT|WITH)\b", raw_tq, re.I))
    if is_sql:
        validate_readonly_sql(raw_tq, dialect=dialect)
        df = DataConnectorEngine.extract_dataframe(
            src.source_type,
            src.config_json or {},
            creds,
            query=raw_tq,
            max_rows=max_rows,
        )
    else:
        df = DataConnectorEngine.extract_dataframe(
            src.source_type,
            src.config_json or {},
            creds,
            table_name=raw_tq,
            max_rows=max_rows,
        )
    return src, df


def inspect_external_db_for_process_mining(
    db: Session,
    *,
    user: User,
    data_source_id: str,
    table_or_query: str = "",
    preview_limit: int = 25,
) -> dict[str, Any]:
    src = get_data_source_for_org(db, data_source_id, user.organization_id)
    if not permission_resolver.resolve(db, user, "data_source", src.id, "view").allowed:
        raise PermissionError("دسترسی مشاهده این پایگاه‌داده مجاز نیست.")
    if not permission_resolver.resolve(db, user, "data_source", src.id, "execute_query").allowed:
        raise PermissionError("دسترسی اجرای کوئری روی این پایگاه‌داده مجاز نیست.")

    creds = _decrypt_ds_creds(db, src.id)
    tables: list[dict[str, Any]] = []
    try:
        tables = DataConnectorEngine.list_tables_and_columns(
            src.source_type, src.config_json or {}, creds
        )
    except Exception as exc:
        if not (table_or_query or "").strip():
            raise ValueError(f"خطا در اتصال و دریافت فهرست جداول پایگاه‌داده آنلاین: {exc}") from exc

    target = (table_or_query or "").strip() or (tables[0]["table_name"] if tables else "")
    columns: list[dict[str, Any]] = []
    sample_rows: list[dict[str, Any]] = []
    suggested_map: dict[str, str] = {}

    if target:
        _, df = _extract_external_db_df(
            db, user=user, data_source_id=src.id, table_or_query=target, max_rows=max(1, min(preview_limit, 100))
        )
        columns = [{"name": str(c), "type": str(df[c].dtype)} for c in df.columns]
        sample_rows = [
            {
                str(k): (
                    None
                    if (v is None or (isinstance(v, float) and math.isnan(v)))
                    else (v.isoformat() if hasattr(v, "isoformat") else v)
                )
                for k, v in row.items()
            }
            for row in df.head(preview_limit).to_dict(orient="records")
        ]
        # Auto-suggest standard process mining columns via unified 14-field contract + fallback aliases
        canon_sug = suggest_canonical_mapping([{"name": str(c["name"])} for c in columns])
        cm = canon_sug.get("mapping") or {}
        if cm.get("step_name"):
            suggested_map["activity"] = cm["step_name"]
        if cm.get("object_id"):
            suggested_map["case_id"] = cm["object_id"]
        if cm.get("entered_at"):
            suggested_map["timestamp"] = cm["entered_at"]
        if cm.get("exited_at"):
            suggested_map["end_time"] = cm["exited_at"]
        if cm.get("wait_value"):
            suggested_map["wait_hours"] = cm["wait_value"]
        if cm.get("standard_value"):
            suggested_map["sla_hours"] = cm["standard_value"]
        if cm.get("assignee"):
            suggested_map["actor"] = cm["assignee"]
        if cm.get("status"):
            suggested_map["status"] = cm["status"]
        if cm.get("process_name"):
            suggested_map["process_name"] = cm["process_name"]
        if cm.get("row_id"):
            suggested_map["row_id"] = cm["row_id"]
        if cm.get("org_post"):
            suggested_map["org_post"] = cm["org_post"]
        if cm.get("office"):
            suggested_map["office"] = cm["office"]
        if cm.get("deputy"):
            suggested_map["deputy"] = cm["deputy"]

        alias_map = {
            "activity": ["step_name", "activity", "activity_name", "step", "task", "گام", "مرحله"],
            "case_id": ["case_id", "request_code", "request_id", "case_code", "instance_id", "ticket_id", "پرونده", "شماره_درخواست"],
            "timestamp": ["entered_at", "timestamp", "started_at", "event_time", "created_at", "تاریخ", "زمان"],
            "wait_hours": ["wait_hours", "wait_time", "waiting_hours", "queue_hours", "مدت_انتظار"],
            "processing_hours": ["processing_hours", "duration_hours", "work_hours", "service_hours"],
            "sla_hours": ["sla_hours", "sla", "sla_target", "target_hours"],
            "actor": ["assignee_name", "actor", "actor_name", "assignee", "owner", "کارشناس"],
            "status": ["status", "state", "وضعیت"],
            "rework_flag": ["is_rework", "rework", "rework_flag", "دوباره‌کاری"],
            "process_name": ["process_name", "workflow_name", "process", "فرآیند"],
        }
        col_lows = {str(c["name"]).lower(): str(c["name"]) for c in columns}
        for key, aliases in alias_map.items():
            if suggested_map.get(key):
                continue
            for al in aliases:
                if al in col_lows:
                    suggested_map[key] = col_lows[al]
                    break
                matched = next((orig for low, orig in col_lows.items() if al in low), None)
                if matched:
                    suggested_map[key] = matched
                    break

    return {
        "data_source_id": src.id,
        "data_source_name": src.name,
        "source_type": src.source_type,
        "tables": tables,
        "selected_table_or_query": target,
        "columns": columns,
        "sample_rows": sample_rows,
        "suggested_column_mapping": suggested_map,
    }


def suggest_step_mappings(
    db: Session,
    *,
    user: User,
    process_version: ProcessVersion,
    link: ProcessDatasetLink,
) -> dict[str, Any]:
    bpmn_acts = (
        db.query(ProcessActivity)
        .filter(ProcessActivity.process_version_id == process_version.id)
        .order_by(ProcessActivity.order_index)
        .all()
    )
    task_acts = [a for a in bpmn_acts if a.activity_type not in ("startEvent", "endEvent")]

    excel_steps: list[dict[str, Any]] = []
    if link.dataset_id:
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == link.dataset_id, Dataset.organization_id == user.organization_id)
            .first()
        )
        col_map = dict(link.column_mapping_json or {})
        step_col = col_map.get("activity") or col_map.get("step_name")
        proc_col = col_map.get("process_name")
        proc_filter = col_map.get("process_name_value")
        if ds and step_col:
            cols_meta = warehouse.describe_table(ds.warehouse_table)
            col_names = {c["column_name"] for c in cols_meta}
            if step_col not in col_names:
                raise ValueError(f"ستون گام «{step_col}» در دیتاست «{ds.name}» یافت نشد (ستون‌های موجود: {', '.join(sorted(col_names)[:15])}).")
            sec_ctx = build_data_security_context(db, user, dataset_id=ds.id)
            cte_sql, params, _ = build_security_cte_sql(ds.warehouse_table, cols_meta, sec_ctx)
            where_parts = [f"{_sql_norm_col(step_col)} <> ''"]
            if proc_col and proc_filter and proc_col in col_names:
                where_parts.append(f"{_sql_norm_col(proc_col)} = ?")
                params.append(normalize_persian_text(proc_filter))
            sql = (
                f"WITH {cte_sql} "
                f"SELECT {_sql_norm_col(step_col)} AS step_name, COUNT(*) AS cnt "
                f'FROM "{ds.warehouse_table}" WHERE {" AND ".join(where_parts)} GROUP BY 1 ORDER BY cnt DESC LIMIT 250'
            )
            try:
                res = warehouse.execute_query(sql, params, limit=250)
                for r in res["rows"]:
                    excel_steps.append({"step_name": str(r["step_name"]), "row_count": int(r["cnt"])})
            except Exception as exc:
                raise ValueError(f"خطا در استخراج گام‌ها از دیتاست: {exc}") from exc
    elif link.source_mode == "external_db" and link.data_source_id:
        col_map = dict(link.column_mapping_json or {})
        step_col = col_map.get("activity") or col_map.get("step_name")
        proc_col = col_map.get("process_name")
        proc_filter = col_map.get("process_name_value")
        if step_col:
            _, df = _extract_external_db_df(
                db,
                user=user,
                data_source_id=link.data_source_id,
                table_or_query=link.table_or_query,
                max_rows=25000,
            )
            if step_col not in df.columns:
                raise ValueError(f"ستون گام «{step_col}» در خروجی پایگاه‌داده آنلاین یافت نشد.")
            if proc_col and proc_filter and proc_col in df.columns:
                pf_norm = normalize_persian_text(proc_filter)
                df = df[df[proc_col].astype(str).map(normalize_persian_text) == pf_norm]
            counts = Counter(
                normalize_persian_text(str(v))
                for v in df[step_col].dropna().tolist()
                if normalize_persian_text(str(v))
            )
            for sname, cnt in counts.most_common(250):
                excel_steps.append({"step_name": sname, "row_count": int(cnt)})

    existing_maps = {
        (m.excel_step_name, m.stable_step_id): m
        for m in db.query(ProcessActivityMapping).filter(ProcessActivityMapping.link_id == link.id).all()
    }

    suggestions: list[dict[str, Any]] = []
    matched_bpmn: set[str] = set()
    matched_excel: set[str] = set()

    for ex in excel_steps:
        sname = ex["step_name"]
        # Check previously persisted confirmed mapping first
        prev = next((m for (es, _), m in existing_maps.items() if es == sname), None)
        if prev:
            suggestions.append(
                {
                    "excel_step_name": sname,
                    "row_count": ex["row_count"],
                    "stable_step_id": prev.stable_step_id,
                    "bpmn_element_id": prev.bpmn_element_id,
                    "bpmn_step_label": prev.bpmn_step_label,
                    "match_type": prev.match_type,
                    "confidence": prev.confidence,
                    "is_confirmed": prev.is_confirmed,
                }
            )
            matched_bpmn.add(prev.stable_step_id)
            matched_excel.add(sname)
            continue

        best_act: Optional[ProcessActivity] = None
        best_sim = 0.0
        for act in task_acts:
            sim = max(_token_similarity(sname, act.name), _token_similarity(sname, act.bpmn_element_id))
            if sim > best_sim:
                best_sim = sim
                best_act = act

        if best_act and best_sim >= 0.55:
            mtype = "exact" if best_sim >= 0.99 else ("normalized" if best_sim >= 0.85 else "fuzzy")
            suggestions.append(
                {
                    "excel_step_name": sname,
                    "row_count": ex["row_count"],
                    "stable_step_id": best_act.stable_step_id,
                    "bpmn_element_id": best_act.bpmn_element_id,
                    "bpmn_step_label": best_act.name,
                    "match_type": mtype,
                    "confidence": round(best_sim, 2),
                    "is_confirmed": mtype == "exact",
                }
            )
            matched_bpmn.add(best_act.stable_step_id)
            matched_excel.add(sname)
        else:
            suggestions.append(
                {
                    "excel_step_name": sname,
                    "row_count": ex["row_count"],
                    "stable_step_id": None,
                    "bpmn_element_id": None,
                    "bpmn_step_label": None,
                    "match_type": "unmatched",
                    "confidence": 0.0,
                    "is_confirmed": False,
                }
            )

    unmatched_bpmn = [
        {"stable_step_id": a.stable_step_id, "bpmn_element_id": a.bpmn_element_id, "name": a.name}
        for a in task_acts
        if a.stable_step_id not in matched_bpmn
    ]
    unmatched_excel = [ex for ex in excel_steps if ex["step_name"] not in matched_excel]

    return {
        "link_id": link.id,
        "process_version_id": process_version.id,
        "bpmn_activities": [
            {
                "id": a.id,
                "stable_step_id": a.stable_step_id,
                "bpmn_element_id": a.bpmn_element_id,
                "name": a.name,
                "activity_type": a.activity_type,
                "sla_hours": a.sla_hours,
            }
            for a in task_acts
        ],
        "excel_steps": excel_steps,
        "suggestions": suggestions,
        "unmatched_bpmn_steps": unmatched_bpmn,
        "unmatched_excel_steps": unmatched_excel,
    }


def save_confirmed_step_mappings(
    db: Session,
    *,
    user: User,
    link: ProcessDatasetLink,
    process_version: ProcessVersion,
    mappings: list[dict[str, Any]],
    review_notes: str = "",
) -> ProcessMappingReview:
    acts_by_stable = {
        a.stable_step_id: a
        for a in db.query(ProcessActivity).filter(ProcessActivity.process_version_id == process_version.id).all()
    }
    db.query(ProcessActivityMapping).filter(ProcessActivityMapping.link_id == link.id).delete()
    db.flush()

    matched_bpmn: set[str] = set()
    confirmed_cnt = 0
    for item in mappings:
        excel_name = str(item.get("excel_step_name") or "").strip()
        stable_id = str(item.get("stable_step_id") or "").strip()
        if not excel_name or not stable_id:
            continue
        act = acts_by_stable.get(stable_id)
        db.add(
            ProcessActivityMapping(
                organization_id=user.organization_id,
                link_id=link.id,
                process_activity_id=act.id if act else None,
                stable_step_id=stable_id,
                bpmn_element_id=act.bpmn_element_id if act else str(item.get("bpmn_element_id") or stable_id),
                bpmn_step_label=act.name if act else str(item.get("bpmn_step_label") or stable_id),
                excel_step_name=excel_name,
                match_type=str(item.get("match_type") or "manual"),
                confidence=float(item.get("confidence") or 1.0),
                relation_cardinality=str(item.get("relation_cardinality") or "1:1"),
                is_confirmed=bool(item.get("is_confirmed", True)),
                confirmed_by=user.id,
                notes=str(item.get("notes") or ""),
            )
        )
        matched_bpmn.add(stable_id)
        confirmed_cnt += 1

    from datetime import datetime, timezone

    link.is_confirmed = True
    link.confirmed_by = user.id
    link.confirmed_at = datetime.now(timezone.utc)

    unmatched_bpmn_cnt = sum(
        1 for sid, a in acts_by_stable.items()
        if a.activity_type not in ("startEvent", "endEvent") and sid not in matched_bpmn
    )
    review = ProcessMappingReview(
        organization_id=user.organization_id,
        link_id=link.id,
        reviewer_id=user.id,
        status="confirmed",
        matched_count=confirmed_cnt,
        unmatched_bpmn_count=unmatched_bpmn_cnt,
        unmatched_excel_count=sum(1 for m in mappings if not m.get("stable_step_id")),
        review_notes=review_notes.strip(),
        snapshot_json={"mappings": mappings},
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def _compute_bottleneck_score_for_step(
    kpis: dict[str, Any],
    rule: Optional[ProcessBottleneckRule],
) -> tuple[float, str]:
    expr = rule.formula_expression if rule else DEFAULT_BOTTLENECK_FORMULA
    warn_t = float(rule.warning_threshold if rule else 45.0)
    crit_t = float(rule.critical_threshold if rule else 78.0)

    vars_map = {
        "avg_wait": float(kpis.get("avg_wait_hours") or 0.0),
        "median_wait": float(kpis.get("median_wait_hours") or 0.0),
        "p90_wait": float(kpis.get("p90_wait_hours") or 0.0),
        "max_wait": float(kpis.get("max_wait_hours") or 0.0),
        "avg_processing": float(kpis.get("avg_processing_hours") or 0.0),
        "cycle_time": float(kpis.get("cycle_time_hours") or 0.0),
        "lead_time": float(kpis.get("lead_time_hours") or 0.0),
        "pending_count": float(kpis.get("pending_count") or 0.0),
        "completed_count": float(kpis.get("completed_count") or 0.0),
        "volume_count": float(kpis.get("volume_count") or 0.0),
        "overdue_count": float(kpis.get("overdue_count") or 0.0),
        "sla_breach_pct": float(kpis.get("sla_breach_pct") or 0.0),
        "sla_compliance_pct": float(kpis.get("sla_compliance_pct") or 100.0),
        "rework_rate": float(kpis.get("rework_rate_pct") or 0.0),
        "loop_count": float(kpis.get("loop_count") or 0.0),
        "handoff_count": float(kpis.get("handoff_count") or 0.0),
        "flow_share": float(kpis.get("flow_share_pct") or 0.0),
    }
    try:
        score = max(0.0, min(100.0, round(safe_eval_arithmetic_ast(expr, vars_map, allowed_vars=BOTTLENECK_ALLOWED_VARS), 1)))
    except Exception:
        score = max(0.0, min(100.0, round(safe_eval_arithmetic_ast(DEFAULT_BOTTLENECK_FORMULA, vars_map, allowed_vars=BOTTLENECK_ALLOWED_VARS), 1)))

    if score >= crit_t:
        level = "critical"
    elif score >= warn_t:
        level = "high"
    elif score >= warn_t * 0.65:
        level = "medium"
    else:
        level = "normal"
    return score, level


def _load_active_rule(db: Session, org_id: str, process_id: Optional[str]) -> Optional[ProcessBottleneckRule]:
    q = db.query(ProcessBottleneckRule).filter(
        ProcessBottleneckRule.organization_id == org_id,
        ProcessBottleneckRule.is_active == True,
    )
    if process_id:
        r = q.filter(ProcessBottleneckRule.process_id == process_id).order_by(ProcessBottleneckRule.updated_at.desc()).first()
        if r:
            return r
    return q.filter(ProcessBottleneckRule.process_id == None).order_by(ProcessBottleneckRule.updated_at.desc()).first()


def preview_bottleneck_formula(
    db: Session,
    *,
    organization_id: str,
    process_id: str,
    formula_expression: str,
    warning_threshold: float,
    critical_threshold: float,
) -> dict[str, Any]:
    ok, err_msg, refs = validate_formula_ast_only(formula_expression, allowed_vars=BOTTLENECK_ALLOWED_VARS)
    if not ok:
        raise ValueError(err_msg or "فرمول نامعتبر است.")

    snap = (
        db.query(ProcessAnalysisSnapshot)
        .filter(
            ProcessAnalysisSnapshot.organization_id == organization_id,
            ProcessAnalysisSnapshot.process_id == process_id,
        )
        .order_by(ProcessAnalysisSnapshot.created_at.desc())
        .first()
    )
    if not snap:
        return {"valid": True, "referenced_vars": refs, "preview_steps": []}

    results = (
        db.query(ProcessBottleneckResult)
        .filter(ProcessBottleneckResult.snapshot_id == snap.id)
        .order_by(ProcessBottleneckResult.rank_order)
        .all()
    )
    temp_rule = ProcessBottleneckRule(
        organization_id=organization_id,
        process_id=process_id,
        name="پیش‌نمایش",
        formula_expression=formula_expression,
        warning_threshold=warning_threshold,
        critical_threshold=critical_threshold,
    )
    preview: list[dict[str, Any]] = []
    for r in results:
        new_score, new_lvl = _compute_bottleneck_score_for_step(r.kpis_json or {}, temp_rule)
        preview.append(
            {
                "step_name": r.step_name,
                "stable_step_id": r.stable_step_id,
                "previous_score": r.bottleneck_score,
                "previous_level": r.bottleneck_level,
                "new_score": new_score,
                "new_level": new_lvl,
                "delta": round(new_score - float(r.bottleneck_score or 0.0), 1),
            }
        )
    preview.sort(key=lambda x: x["new_score"], reverse=True)
    return {"valid": True, "referenced_vars": refs, "preview_steps": preview}


def run_process_mining_v13(
    db: Session,
    *,
    user: User,
    process: ProcessDefinition,
    version: Optional[ProcessVersion] = None,
    link: Optional[ProcessDatasetLink] = None,
    source_mode: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    step_names: Optional[list[str]] = None,
    only_bottlenecks: bool = False,
) -> dict[str, Any]:
    """Executes full 18-KPI Process Mining + Conformance + Bottleneck + Suggestion generation and persists snapshot."""
    dt_from = None
    dt_to = None
    if date_from and str(date_from).strip():
        dt_from = parse_flexible_date(str(date_from).strip())
    if date_to and str(date_to).strip():
        dt_to = parse_flexible_date(str(date_to).strip())
        if dt_to is not None and dt_to.hour == 0 and dt_to.minute == 0 and dt_to.second == 0:
            dt_to = dt_to.replace(hour=23, minute=59, second=59)
    step_filter_set = {normalize_persian_text(s) for s in (step_names or []) if str(s).strip()}
    if not version and process.active_version_id:
        version = db.query(ProcessVersion).filter(ProcessVersion.id == process.active_version_id).first()
    if not version:
        version = (
            db.query(ProcessVersion)
            .filter(ProcessVersion.process_id == process.id)
            .order_by(ProcessVersion.version_number.desc())
            .first()
        )

    acts = (
        db.query(ProcessActivity)
        .filter(ProcessActivity.process_version_id == version.id)
        .order_by(ProcessActivity.order_index)
        .all()
        if version
        else []
    )
    flows = (
        db.query(ProcessFlow)
        .filter(ProcessFlow.process_version_id == version.id)
        .all()
        if version
        else []
    )
    acts_by_stable = {a.stable_step_id: a for a in acts}
    acts_by_elem = {a.bpmn_element_id: a for a in acts}

    if not link:
        link = (
            db.query(ProcessDatasetLink)
            .filter(
                ProcessDatasetLink.organization_id == user.organization_id,
                ProcessDatasetLink.process_id == process.id,
            )
            .order_by(ProcessDatasetLink.updated_at.desc())
            .first()
        )

    mode = source_mode or (link.source_mode if link else "live_instances")
    step_map_lookup: dict[str, ProcessActivityMapping] = {}
    if link:
        for m in db.query(ProcessActivityMapping).filter(ProcessActivityMapping.link_id == link.id).all():
            step_map_lookup[normalize_persian_text(m.excel_step_name)] = m

    uncomputable: list[dict[str, str]] = []
    rows_events: list[dict[str, Any]] = []
    total_rows = 0
    source_provenance: dict[str, Any] = {"source_mode": mode}

    allowed_edges: set[tuple[str, str]] = set()
    for fl in flows:
        s_act = acts_by_elem.get(fl.source_element_id)
        t_act = acts_by_elem.get(fl.target_element_id)
        if s_act and t_act and s_act.activity_type != "startEvent" and t_act.activity_type != "endEvent":
            allowed_edges.add((s_act.stable_step_id, t_act.stable_step_id))

    def _resolve_stable(step_name: str, explicit_sid: Optional[str] = None) -> Optional[str]:
        if explicit_sid and explicit_sid in acts_by_stable:
            return explicit_sid
        ns = normalize_persian_text(step_name)
        m = step_map_lookup.get(ns)
        if m:
            return m.stable_step_id
        for sid, act in acts_by_stable.items():
            if normalize_persian_text(act.name) == ns or sid == step_name:
                return sid
        return None

    sql_trace_done = False
    step_loops: Counter[str] = Counter()
    step_handoffs: Counter[str] = Counter()
    transitions: Counter[tuple[str, str]] = Counter()
    variant_counter: Counter[tuple[str, ...]] = Counter()
    sql_variants: list[dict[str, Any]] = []
    deviations_list: list[dict[str, Any]] = []
    lead_times: list[float] = []
    sql_total_cases = 0
    sql_conformant_cases = 0
    sql_avg_lead_h: Optional[float] = None
    contract_ana: dict[str, Any] = {}

    if mode == "offline_dataset":
        if not (link and link.dataset_id):
            raise ValueError("برای اجرای کاوش آفلاین، اتصال مجموعه‌داده (Dataset) الزامی است.")
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == link.dataset_id, Dataset.organization_id == user.organization_id)
            .first()
        )
        if not ds:
            raise ValueError("مجموعه‌داده متصل‌شده یافت نشد.")
        source_provenance = {
            "source_mode": "offline_dataset",
            "dataset_id": ds.id,
            "dataset_name": ds.name,
            "dataset_data_version": ds.data_version,
            "is_stale": False,
        }
        col_map = dict(link.column_mapping_json or {})
        step_col = col_map.get("activity") or col_map.get("step_name")
        if not step_col:
            raise ValueError("ستون نام گام/فعالیت در نگاشت دیتاست مشخص نشده است.")

        case_col = col_map.get("case_id") or col_map.get("object_id") or col_map.get("request_id")
        ts_col = col_map.get("timestamp") or col_map.get("entered_at") or col_map.get("start_time")
        end_ts_col = col_map.get("end_time") or col_map.get("exited_at")
        wait_col = col_map.get("wait_hours") or col_map.get("wait_value")
        proc_dur_col = col_map.get("processing_hours")
        sla_col = col_map.get("sla_hours") or col_map.get("standard_value")
        actor_col = col_map.get("actor") or col_map.get("assignee")
        status_col = col_map.get("status")
        rework_col = col_map.get("rework_flag")
        proc_col = col_map.get("process_name")
        proc_filter = col_map.get("process_name_value")

        if not wait_col:
            uncomputable.append({"metric": "avg_wait_hours/median/p90", "reason_fa": "ستون مدت انتظار در دیتاست نگاشت نشده است.", "reason_en": "wait_hours column not mapped"})
        if not proc_dur_col and not (ts_col and end_ts_col):
            uncomputable.append({"metric": "avg_processing_hours", "reason_fa": "ستون مدت زمان پردازش در دیتاست وجود ندارد.", "reason_en": "processing_hours column not mapped"})
        if not case_col:
            uncomputable.append({"metric": "lead_time_hours/conformance", "reason_fa": "ستون شناسه پرونده (case_id) نگاشت نشده است؛ تحلیل ترتیب مسیرها محدود است.", "reason_en": "case_id column not mapped"})

        cols_meta = warehouse.describe_table(ds.warehouse_table)
        col_t_map = {str(m.get("column_name")): str(m.get("column_type") or "") for m in cols_meta if m.get("column_name")}
        sec_ctx = build_data_security_context(db, user, dataset_id=ds.id)
        sub_sql, base_params, visible_cols = build_security_projection_and_where(ds.warehouse_table, cols_meta, sec_ctx)
        vis_set = set(visible_cols)
        if step_col not in vis_set:
            raise ValueError("دسترسی به ستون گام فرآیند طبق سیاست امنیت ستونی (CLS) محدود شده است.")

        where_parts = [f"{_sql_norm_col(step_col)} <> ''"]
        params = list(base_params)
        if proc_col and proc_filter and proc_col in vis_set:
            where_parts.append(f"{_sql_norm_col(proc_col)} = ?")
            params.append(normalize_persian_text(proc_filter))
        if step_filter_set:
            placeholders = ", ".join("?" for _ in step_filter_set)
            where_parts.append(f"{_sql_norm_col(step_col)} IN ({placeholders})")
            params.extend(sorted(step_filter_set))

        ts_valid = ts_col if (ts_col and ts_col in vis_set) else None
        if (dt_from is not None or dt_to is not None) and ts_valid:
            ts_filt_expr = _sql_ts_expr(ts_valid, col_t_map.get(ts_valid))
            if dt_from is not None:
                where_parts.append(f"{ts_filt_expr} >= TRY_CAST(? AS TIMESTAMPTZ)")
                params.append(dt_from.isoformat())
            if dt_to is not None:
                where_parts.append(f"{ts_filt_expr} <= TRY_CAST(? AS TIMESTAMPTZ)")
                params.append(dt_to.isoformat())

        base_cte = (
            f"_v13_sec AS ({sub_sql}), "
            f"_proc_base AS (SELECT *, ROW_NUMBER() OVER () AS __v13_seq_idx FROM _v13_sec WHERE {' AND '.join(where_parts)})"
        )

        # 100% SQL pushdown step aggregation over full dataset (handles Persian/Arabic numerals, Jalali & nullable SLA)
        wait_expr = _sql_num_expr(wait_col, col_t_map.get(wait_col)) if wait_col and wait_col in vis_set else "CAST(NULL AS DOUBLE)"
        proc_expr = _sql_num_expr(proc_dur_col, col_t_map.get(proc_dur_col)) if proc_dur_col and proc_dur_col in vis_set else "CAST(NULL AS DOUBLE)"
        sla_raw_expr = _sql_num_expr(sla_col, col_t_map.get(sla_col)) if sla_col and sla_col in vis_set else "CAST(NULL AS DOUBLE)"
        sla_expr = f"CASE WHEN {sla_raw_expr} > 0 THEN {sla_raw_expr} ELSE CAST(NULL AS DOUBLE) END"
        if status_col and status_col in vis_set:
            status_case = sql_status_bucket_expr(
                status_col,
                custom_finished=col_map.get("finished_status_values"),
                custom_in_progress=col_map.get("pending_status_values"),
            )
            pending_expr = f"CASE WHEN {status_case} = 'finished' THEN 0 ELSE 1 END"
        else:
            pending_expr = "1"
        rework_expr = (
            f"CASE WHEN LOWER(COALESCE(CAST(\"{rework_col}\" AS VARCHAR), '')) IN ('1','true','yes','rework','بله','دوباره‌کاری') THEN 1 ELSE 0 END"
            if rework_col and rework_col in vis_set
            else "0"
        )
        if wait_col and sla_col and wait_col in vis_set and sla_col in vis_set:
            overdue_expr = f"CASE WHEN {wait_expr} IS NOT NULL AND {sla_expr} IS NOT NULL AND {wait_expr} > {sla_expr} THEN 1 ELSE 0 END"
        elif status_col and status_col in vis_set:
            overdue_expr = (
                f"CASE WHEN LOWER(COALESCE(CAST(\"{status_col}\" AS VARCHAR), '')) LIKE '%تاخیر%' "
                f"OR LOWER(COALESCE(CAST(\"{status_col}\" AS VARCHAR), '')) LIKE '%overdue%' THEN 1 ELSE 0 END"
            )
        else:
            overdue_expr = "0"
        actor_sel = _sql_norm_col(actor_col) if actor_col and actor_col in vis_set else "''"

        agg_sql = (
            f"WITH {base_cte} "
            f"SELECT {_sql_norm_col(step_col)} AS step_name, "
            f"COUNT(*) AS volume_count, "
            f"SUM({pending_expr}) AS pending_count, "
            f"COUNT(*) - SUM({pending_expr}) AS completed_count, "
            f"AVG({wait_expr}) AS avg_wait, "
            f"MEDIAN({wait_expr}) AS median_wait, "
            f"QUANTILE_CONT({wait_expr}, 0.9) AS p90_wait, "
            f"MAX({wait_expr}) AS max_wait, "
            f"AVG({proc_expr}) AS avg_proc, "
            f"AVG({sla_expr}) AS sla_target, "
            f"SUM({overdue_expr}) AS overdue_cnt, "
            f"SUM({rework_expr}) AS rework_cnt, "
            f"COUNT(DISTINCT NULLIF({actor_sel}, '')) AS unique_actors "
            f"FROM _proc_base GROUP BY 1 ORDER BY volume_count DESC"
        )
        agg_res = warehouse.execute_query(agg_sql, params, limit=500)
        step_rows = agg_res["rows"]
        total_rows = sum(int(r.get("volume_count") or 0) for r in step_rows)

        step_sql_stats = {
            str(r["step_name"]): {
                "volume_count": int(r.get("volume_count") or 0),
                "pending_count": int(r.get("pending_count") or 0),
                "completed_count": int(r.get("completed_count") or 0),
                "avg_wait_hours": round(float(r["avg_wait"]), 2) if r.get("avg_wait") is not None else None,
                "median_wait_hours": round(float(r["median_wait"]), 2) if r.get("median_wait") is not None else None,
                "p90_wait_hours": round(float(r["p90_wait"]), 2) if r.get("p90_wait") is not None else None,
                "max_wait_hours": round(float(r["max_wait"]), 2) if r.get("max_wait") is not None else None,
                "avg_processing_hours": round(float(r["avg_proc"]), 2) if r.get("avg_proc") is not None else None,
                "sla_target_hours": round(float(r["sla_target"]), 2) if r.get("sla_target") is not None else None,
                "overdue_count": int(r.get("overdue_cnt") or 0),
                "rework_count": int(r.get("rework_cnt") or 0),
                "unique_actors": int(r.get("unique_actors") or 0),
            }
            for r in step_rows
        }

        # Unified contract analytics across 100% of rows
        contract_cfg = {
            "process_name": proc_col if (proc_col and proc_col in vis_set) else None,
            "object_id": case_col if (case_col and case_col in vis_set) else None,
            "row_id": (col_map.get("row_id") if col_map.get("row_id") in vis_set else None),
            "step_name": step_col,
            "entered_at": ts_valid,
            "exited_at": end_ts_col if (end_ts_col and end_ts_col in vis_set) else None,
            "wait_value": wait_col if (wait_col and wait_col in vis_set) else None,
            "standard_value": sla_col if (sla_col and sla_col in vis_set) else None,
            "sla_hours": sla_col if (sla_col and sla_col in vis_set) else None,
            "status": status_col if (status_col and status_col in vis_set) else None,
            "assignee": actor_col if (actor_col and actor_col in vis_set) else None,
            "org_post": col_map.get("org_post") if col_map.get("org_post") in vis_set else None,
            "office": col_map.get("office") if col_map.get("office") in vis_set else None,
            "deputy": col_map.get("deputy") if col_map.get("deputy") in vis_set else None,
            "wait_unit": str(col_map.get("wait_unit") or "hours"),
            "standard_unit": str(col_map.get("standard_unit") or "hours"),
            "display_unit": str(col_map.get("display_unit") or "hours"),
        }
        contract_ana = compute_event_object_trace_analytics(
            base_cte,
            params,
            contract_cfg,
            active_process=proc_filter,
            eff_ctx=sec_ctx,
            wait_unit=contract_cfg["wait_unit"],
            standard_unit=contract_cfg["standard_unit"],
            display_unit=contract_cfg["display_unit"],
            cols_meta=cols_meta,
        )

        # 100%-Row SQL Trace Conformance, Loops, Handoffs, Variants & Lead Time (ZERO 50k LIMIT!)
        if case_col and case_col in vis_set and total_rows > 0:
            sql_trace_done = True
            cid_sel = _sql_norm_col(case_col)
            sname_sel = _sql_norm_col(step_col)
            ts_sel = _sql_ts_expr(ts_valid, col_t_map.get(ts_valid)) if ts_valid else "CAST(NULL AS TIMESTAMPTZ)"
            end_sel = (
                _sql_ts_expr(end_ts_col, col_t_map.get(end_ts_col))
                if end_ts_col and end_ts_col in vis_set
                else ts_sel
            )
            row_id_col = col_map.get("row_id") if col_map.get("row_id") in vis_set else None
            row_id_sel = (
                f"{sql_numeric_expr(row_id_col, col_t_map.get(row_id_col))} AS __v13_row_id"
                if row_id_col
                else "CAST(NULL AS DOUBLE) AS __v13_row_id"
            )
            order_key = (
                "COALESCE(__v13_row_id, 999999999999.0), COALESCE(ts, TIMESTAMPTZ '9999-12-31 00:00:00Z'), __v13_seq_idx"
                if row_id_col
                else "COALESCE(ts, TIMESTAMPTZ '9999-12-31 00:00:00Z'), __v13_seq_idx"
            )

            # Build deterministic SQL mapping from normalized step name -> stable_step_id
            sid_case_parts: list[str] = []
            sid_params: list[str] = []
            seen_norm_s: set[str] = set()
            for ns_k, m_obj in step_map_lookup.items():
                if ns_k and m_obj.stable_step_id and ns_k not in seen_norm_s:
                    seen_norm_s.add(ns_k)
                    sid_case_parts.append("WHEN LOWER(sname) = LOWER(?) THEN ?")
                    sid_params.extend([ns_k, m_obj.stable_step_id])
            for sid, a_obj in acts_by_stable.items():
                ns_a = normalize_persian_text(a_obj.name)
                if ns_a and ns_a not in seen_norm_s:
                    seen_norm_s.add(ns_a)
                    sid_case_parts.append("WHEN LOWER(sname) = LOWER(?) THEN ?")
                    sid_params.extend([ns_a, sid])
            sid_sql = (
                f"(CASE {' '.join(sid_case_parts)} ELSE CAST(NULL AS VARCHAR) END)"
                if sid_case_parts
                else "CAST(NULL AS VARCHAR)"
            )

            allowed_edge_strs = sorted({f"{a}->{b}" for a, b in allowed_edges})
            wrong_seq_sql = "0"
            ws_params: list[str] = []
            if allowed_edge_strs:
                edge_ph = ", ".join("?" for _ in allowed_edge_strs)
                wrong_seq_sql = (
                    f"CASE WHEN prev_sid IS NOT NULL AND sid IS NOT NULL AND prev_sid <> sid "
                    f"AND NOT ((prev_sid || '->' || sid) IN ({edge_ph})) THEN 1 ELSE 0 END"
                )
                ws_params.extend(allowed_edge_strs)
            unexp_sql = "CASE WHEN prev_sname IS NULL AND sid IS NULL THEN 1 ELSE 0 END" if (version and acts_by_stable) else "0"

            trace_ctes = (
                f"{base_cte}, "
                f"_v13_ev AS ("
                f"  SELECT {cid_sel} AS cid, {sname_sel} AS sname, {ts_sel} AS ts, {end_sel} AS end_ts, "
                f"  {actor_sel} AS actor, {row_id_sel}, __v13_seq_idx, {sid_sql} AS sid "
                f"  FROM _proc_base WHERE {cid_sel} <> ''"
                f"), "
                f"_v13_win AS ("
                f"  SELECT *, "
                f"  LAG(sname) OVER (PARTITION BY cid ORDER BY {order_key}) AS prev_sname, "
                f"  LAG(actor) OVER (PARTITION BY cid ORDER BY {order_key}) AS prev_actor, "
                f"  LAG(sid) OVER (PARTITION BY cid ORDER BY {order_key}) AS prev_sid, "
                f"  ROW_NUMBER() OVER (PARTITION BY cid, sname ORDER BY {order_key}) AS occ_in_case "
                f"  FROM _v13_ev"
                f"), "
                f"_v13_ord AS ("
                f"  SELECT *, "
                f"  CASE WHEN occ_in_case > 1 THEN 1 ELSE 0 END AS is_loop, "
                f"  CASE WHEN prev_actor <> '' AND actor <> '' AND prev_actor <> actor THEN 1 ELSE 0 END AS is_handoff, "
                f"  {wrong_seq_sql} AS is_wrong_seq, "
                f"  {unexp_sql} AS is_unexp "
                f"  FROM _v13_win"
                f"), "
                f"_v13_cases AS ("
                f"  SELECT cid, "
                f"  STRING_AGG(sname, '|||' ORDER BY {order_key}) AS path_str, "
                f"  MAX(is_loop) AS has_loop, MAX(is_wrong_seq) AS has_wrong_seq, MAX(is_unexp) AS has_unexp, "
                f"  EXTRACT(EPOCH FROM (MAX(COALESCE(end_ts, ts)) - MIN(ts))) / 3600.0 AS lead_h "
                f"  FROM _v13_ord GROUP BY cid"
                f")"
            )
            tr_params = params + sid_params + ws_params

            lh_res = warehouse.execute_query(
                f"WITH {trace_ctes} SELECT sname, SUM(is_loop) AS loops, SUM(is_handoff) AS handoffs FROM _v13_ord GROUP BY sname",
                tr_params,
                limit=500,
            )
            for lhr in lh_res["rows"]:
                sn_k = str(lhr.get("sname") or "")
                step_loops[sn_k] = int(lhr.get("loops") or 0)
                step_handoffs[sn_k] = int(lhr.get("handoffs") or 0)

            ed_res = warehouse.execute_query(
                f"WITH {trace_ctes} SELECT prev_sname AS f, sname AS t, COUNT(*) AS cnt "
                f"FROM _v13_ord WHERE prev_sname IS NOT NULL GROUP BY 1, 2 ORDER BY cnt DESC LIMIT 40",
                tr_params,
                limit=40,
            )
            for edr in ed_res["rows"]:
                transitions[(str(edr["f"]), str(edr["t"]))] = int(edr.get("cnt") or 0)

            csum_v13 = warehouse.execute_query(
                f"WITH {trace_ctes} SELECT COUNT(*) AS total_cases, "
                f"SUM(CASE WHEN has_loop = 0 AND has_wrong_seq = 0 AND has_unexp = 0 THEN 1 ELSE 0 END) AS conf_cases, "
                f"AVG(CASE WHEN lead_h >= 0 THEN lead_h END) AS avg_lead_h "
                f"FROM _v13_cases",
                tr_params,
            )
            if csum_v13["rows"]:
                sql_total_cases = int(csum_v13["rows"][0].get("total_cases") or 0)
                sql_conformant_cases = int(csum_v13["rows"][0].get("conf_cases") or 0)
                alh = csum_v13["rows"][0].get("avg_lead_h")
                sql_avg_lead_h = round(float(alh), 2) if alh is not None else None

            var_v13 = warehouse.execute_query(
                f"WITH {trace_ctes} SELECT path_str, COUNT(*) AS cnt "
                f"FROM _v13_cases GROUP BY path_str ORDER BY cnt DESC LIMIT 12",
                tr_params,
                limit=12,
            )
            for vr in var_v13["rows"]:
                cnt_v = int(vr.get("cnt") or 0)
                sql_variants.append({
                    "path": [p for p in str(vr.get("path_str") or "").split("|||") if p],
                    "case_count": cnt_v,
                    "share_pct": round((cnt_v / max(1, sql_total_cases)) * 100.0, 1),
                })

            dev_v13 = warehouse.execute_query(
                f"WITH {trace_ctes} "
                f"SELECT cid, prev_sname, sname, is_loop, is_wrong_seq, is_unexp "
                f"FROM _v13_ord "
                f"WHERE is_loop = 1 OR is_wrong_seq = 1 OR is_unexp = 1 "
                f"LIMIT 100",
                tr_params,
                limit=100,
            )
            for dr in dev_v13["rows"]:
                cid_v = str(dr.get("cid") or "")
                sn_v = str(dr.get("sname") or "")
                ps_v = str(dr.get("prev_sname") or "")
                if dr.get("is_loop"):
                    deviations_list.append({
                        "deviation_type": "self_loop_rework",
                        "case_code": cid_v,
                        "from_step": sn_v,
                        "to_step": sn_v,
                        "expected_step": "",
                        "severity": "medium",
                        "frequency": 1,
                        "description": f"تکرار یا برگشت گام «{sn_v}» در پرونده {cid_v}",
                    })
                elif dr.get("is_wrong_seq"):
                    deviations_list.append({
                        "deviation_type": "wrong_sequence",
                        "case_code": cid_v,
                        "from_step": ps_v,
                        "to_step": sn_v,
                        "expected_step": "",
                        "severity": "high",
                        "frequency": 1,
                        "description": f"انتقال خارج از مدل رسمی BPMN از «{ps_v}» به «{sn_v}»",
                    })
                elif dr.get("is_unexp"):
                    deviations_list.append({
                        "deviation_type": "unexpected_step",
                        "case_code": cid_v,
                        "from_step": sn_v,
                        "to_step": "",
                        "expected_step": "",
                        "severity": "medium",
                        "frequency": 1,
                        "description": f"گام «{sn_v}» در مدل رسمی BPMN تعریف نشده است.",
                    })
    elif mode == "external_db":
        if not (link and link.data_source_id):
            raise ValueError("برای اجرای کاوش آنلاین (external_db)، اتصال پایگاه‌داده ثبت‌شده الزامی است.")
        col_map = dict(link.column_mapping_json or {})
        step_col = col_map.get("activity") or col_map.get("step_name")
        if not step_col:
            raise ValueError("ستون نام گام/فعالیت در نگاشت پایگاه‌داده آنلاین مشخص نشده است.")

        case_col = col_map.get("case_id") or col_map.get("object_id") or col_map.get("request_id")
        ts_col = col_map.get("timestamp") or col_map.get("entered_at") or col_map.get("start_time")
        wait_col = col_map.get("wait_hours") or col_map.get("wait_value")
        proc_dur_col = col_map.get("processing_hours")
        sla_col = col_map.get("sla_hours") or col_map.get("standard_value")
        actor_col = col_map.get("actor") or col_map.get("assignee")
        status_col = col_map.get("status")
        rework_col = col_map.get("rework_flag")
        proc_col = col_map.get("process_name")
        proc_filter = col_map.get("process_name_value")

        ext_max_rows = 100000
        try:
            src, df = _extract_external_db_df(
                db,
                user=user,
                data_source_id=link.data_source_id,
                table_or_query=link.table_or_query,
                max_rows=ext_max_rows,
            )
        except PermissionError:
            raise
        except Exception as exc:
            raise ValueError(f"خطا در اتصال و استخراج مستقیم از پایگاه‌داده آنلاین: {exc}") from exc

        source_provenance = {
            "source_mode": "external_db",
            "data_source_id": src.id,
            "data_source_name": src.name,
            "source_type": src.source_type,
            "table_or_query": link.table_or_query,
            "window_capped": len(df) >= ext_max_rows,
            "max_rows": ext_max_rows,
        }

        if step_col not in df.columns:
            raise ValueError(f"ستون گام «{step_col}» در نتیجه پایگاه‌داده آنلاین یافت نشد.")

        if not wait_col or wait_col not in df.columns:
            uncomputable.append({"metric": "avg_wait_hours/median/p90", "reason_fa": "ستون مدت انتظار در خروجی پایگاه‌داده نگاشت نشده است.", "reason_en": "wait_hours column missing"})
        if not proc_dur_col or proc_dur_col not in df.columns:
            uncomputable.append({"metric": "avg_processing_hours", "reason_fa": "ستون مدت زمان پردازش در پایگاه‌داده آنلاین وجود ندارد.", "reason_en": "processing_hours column missing"})
        if not case_col or case_col not in df.columns:
            uncomputable.append({"metric": "lead_time_hours/conformance", "reason_fa": "ستون شناسه پرونده (case_id) نگاشت نشده است.", "reason_en": "case_id column missing"})

        if proc_col and proc_filter and proc_col in df.columns:
            pf_norm = normalize_persian_text(proc_filter)
            df = df[df[proc_col].astype(str).map(normalize_persian_text) == pf_norm]

        grouped_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

        def _to_float(v: Any) -> Optional[float]:
            if v is None or (isinstance(v, float) and math.isnan(v)) or v == "":
                return None
            return parse_persian_float(v)

        for idx, row in enumerate(df.to_dict(orient="records")):
            sname = normalize_persian_text(str(row.get(step_col) or ""))
            if not sname:
                continue
            if step_filter_set and sname not in step_filter_set:
                continue
            parsed_ts = None
            if ts_col and ts_col in row and row.get(ts_col) is not None:
                try:
                    parsed_ts = parse_flexible_date(row.get(ts_col))
                except Exception:
                    parsed_ts = None
            if dt_from is not None and (parsed_ts is None or parsed_ts < dt_from):
                continue
            if dt_to is not None and (parsed_ts is None or parsed_ts > dt_to):
                continue
            total_rows += 1
            wait_v = _to_float(row.get(wait_col)) if wait_col and wait_col in row else None
            proc_v = _to_float(row.get(proc_dur_col)) if proc_dur_col and proc_dur_col in row else None
            sla_raw_v = _to_float(row.get(sla_col)) if sla_col and sla_col in row else None
            sla_v = sla_raw_v if (sla_raw_v is not None and sla_raw_v > 0) else None
            status_raw = normalize_persian_text(str(row.get(status_col) or "")).lower() if status_col and status_col in row else ""
            is_completed = is_finished_status_text(status_raw) if status_col else True
            rew_raw = normalize_persian_text(str(row.get(rework_col) or "")).lower() if rework_col and rework_col in row else ""
            is_rew = rew_raw in ("1", "true", "yes", "rework", "بله", "دوباره‌کاری")
            actor_v = normalize_persian_text(str(row.get(actor_col) or "")) if actor_col and actor_col in row else ""
            is_overdue = (
                (wait_v is not None and sla_v is not None and sla_v > 0 and wait_v > sla_v)
                or ("تاخیر" in status_raw)
                or ("overdue" in status_raw)
            )

            case_val = (
                normalize_persian_text(str(row.get(case_col) or ""))
                if case_col and case_col in row
                else f"ROW_{idx + 1}"
            )
            ev_rec = {
                "case_code": case_val or f"ROW_{idx + 1}",
                "step_name": sname,
                "ts": parsed_ts,
                "actor": actor_v,
                "wait_hours": wait_v,
                "processing_hours": proc_v,
                "sla_hours": sla_v,
                "is_rework": is_rew,
                "is_completed": is_completed,
                "is_overdue": is_overdue,
                "status": "completed" if is_completed else "pending",
            }
            grouped_rows[sname].append(ev_rec)
            if case_col and case_col in row:
                rows_events.append(ev_rec)

        rows_events.sort(key=lambda r: (r["case_code"], r["ts"].isoformat() if hasattr(r.get("ts"), "isoformat") else str(r.get("ts") or "")))

        step_sql_stats = {}
        for sname, items in grouped_rows.items():
            waits = [float(i["wait_hours"]) for i in items if i["wait_hours"] is not None]
            procs = [float(i["processing_hours"]) for i in items if i["processing_hours"] is not None]
            slas = [float(i["sla_hours"]) for i in items if i["sla_hours"] is not None]
            pending = sum(1 for i in items if not i["is_completed"])
            overdue = sum(1 for i in items if i["is_overdue"])
            rew = sum(1 for i in items if i["is_rework"])
            sw = sorted(waits)
            p90 = sw[min(len(sw) - 1, int(0.9 * len(sw)))] if sw else None
            step_sql_stats[sname] = {
                "volume_count": len(items),
                "pending_count": pending,
                "completed_count": len(items) - pending,
                "avg_wait_hours": round(sum(waits) / len(waits), 2) if waits else None,
                "median_wait_hours": round(statistics.median(waits), 2) if waits else None,
                "p90_wait_hours": round(p90, 2) if p90 is not None else None,
                "max_wait_hours": round(max(waits), 2) if waits else None,
                "avg_processing_hours": round(sum(procs) / len(procs), 2) if procs else None,
                "sla_target_hours": round(sum(slas) / len(slas), 2) if slas else None,
                "overdue_count": overdue,
                "rework_count": rew,
                "unique_actors": len({i["actor"] for i in items if i["actor"]}),
            }
    else:
        # Live instances & events mode
        mode = "live_instances"
        source_provenance = {"source_mode": "live_instances", "process_id": process.id}
        insts = (
            db.query(ProcessInstance)
            .filter(
                ProcessInstance.organization_id == user.organization_id,
                ProcessInstance.process_id == process.id,
            )
            .all()
        )
        inst_case = {i.id: i.case_code for i in insts}
        evs = (
            db.query(ProcessInstanceEvent)
            .filter(
                ProcessInstanceEvent.organization_id == user.organization_id,
                ProcessInstanceEvent.instance_id.in_(list(inst_case.keys()) or ["__none__"]),
            )
            .order_by(ProcessInstanceEvent.instance_id, ProcessInstanceEvent.started_at)
            .all()
        )
        grouped: dict[str, list[ProcessInstanceEvent]] = defaultdict(list)
        for ev in evs:
            sname = ev.activity_name
            if step_filter_set and normalize_persian_text(sname) not in step_filter_set:
                continue
            ev_ts = None
            if ev.started_at:
                ev_ts = ev.started_at if ev.started_at.tzinfo else ev.started_at.replace(tzinfo=timezone.utc)
            if dt_from is not None and (ev_ts is None or ev_ts < dt_from):
                continue
            if dt_to is not None and (ev_ts is None or ev_ts > dt_to):
                continue
            grouped[sname].append(ev)
            rows_events.append(
                {
                    "case_code": inst_case.get(ev.instance_id, ev.instance_id),
                    "step_name": sname,
                    "stable_step_id": ev.stable_step_id,
                    "ts": ev.started_at,
                    "actor": ev.actor_name or "",
                    "wait_hours": ev.wait_hours,
                    "processing_hours": ev.processing_hours,
                    "sla_hours": ev.sla_hours,
                    "is_rework": ev.is_rework,
                    "status": ev.status,
                }
            )
        total_rows = sum(len(v) for v in grouped.values())
        step_sql_stats = {}
        for sname, items in grouped.items():
            waits = [float(i.wait_hours) for i in items if i.wait_hours is not None]
            procs = [float(i.processing_hours) for i in items if i.processing_hours is not None]
            slas = [float(i.sla_hours) for i in items if i.sla_hours is not None and float(i.sla_hours) > 0]
            pending = sum(1 for i in items if not is_finished_status_text(i.status))
            overdue = sum(1 for i in items if i.wait_hours is not None and i.sla_hours is not None and float(i.sla_hours) > 0 and i.wait_hours > i.sla_hours)
            rew = sum(1 for i in items if i.is_rework)
            sw = sorted(waits)
            p90 = sw[min(len(sw) - 1, int(0.9 * len(sw)))] if sw else None
            step_sql_stats[sname] = {
                "volume_count": len(items),
                "pending_count": pending,
                "completed_count": len(items) - pending,
                "avg_wait_hours": round(sum(waits) / len(waits), 2) if waits else None,
                "median_wait_hours": round(statistics.median(waits), 2) if waits else None,
                "p90_wait_hours": round(p90, 2) if p90 is not None else None,
                "max_wait_hours": round(max(waits), 2) if waits else None,
                "avg_processing_hours": round(sum(procs) / len(procs), 2) if procs else None,
                "sla_target_hours": round(sum(slas) / len(slas), 2) if slas else None,
                "overdue_count": overdue,
                "rework_count": rew,
                "unique_actors": len({i.actor_name for i in items if i.actor_name}),
            }

    if not sql_trace_done:
        # Trace reconstruction for loops, handoffs, variants, lead time & conformance (external_db / live_instances)
        traces: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for ev in rows_events:
            traces[ev["case_code"]].append(ev)

        conformant_cases = 0
        for cid, events in traces.items():
            seq_names = [e["step_name"] for e in events]
            variant_counter[tuple(seq_names)] += 1
            seen_in_case: set[str] = set()
            case_conformant = True
            ts_vals = [e["ts"] for e in events if e.get("ts") is not None]
            if len(ts_vals) >= 2:
                try:
                    delta_h = (ts_vals[-1] - ts_vals[0]).total_seconds() / 3600.0
                    if delta_h >= 0:
                        lead_times.append(delta_h)
                except Exception:
                    pass

            for idx, ev in enumerate(events):
                sn = ev["step_name"]
                if sn in seen_in_case:
                    step_loops[sn] += 1
                    case_conformant = False
                    if len(deviations_list) < 200:
                        deviations_list.append(
                            {
                                "deviation_type": "self_loop_rework",
                                "case_code": cid,
                                "from_step": sn,
                                "to_step": sn,
                                "expected_step": "",
                                "severity": "medium",
                                "frequency": 1,
                                "description": f"تکرار یا برگشت گام «{sn}» در پرونده {cid}",
                            }
                        )
                seen_in_case.add(sn)
                if idx > 0:
                    prev = events[idx - 1]
                    transitions[(prev["step_name"], sn)] += 1
                    if prev.get("actor") and ev.get("actor") and prev["actor"] != ev["actor"]:
                        step_handoffs[sn] += 1
                    if allowed_edges:
                        s1 = _resolve_stable(prev["step_name"], prev.get("stable_step_id"))
                        s2 = _resolve_stable(sn, ev.get("stable_step_id"))
                        if s1 and s2 and s1 != s2 and (s1, s2) not in allowed_edges:
                            case_conformant = False
                            if len(deviations_list) < 200:
                                deviations_list.append(
                                    {
                                        "deviation_type": "wrong_sequence",
                                        "case_code": cid,
                                        "from_step": prev["step_name"],
                                        "to_step": sn,
                                        "expected_step": "",
                                        "severity": "high",
                                        "frequency": 1,
                                        "description": f"انتقال خارج از مدل رسمی BPMN از «{prev['step_name']}» به «{sn}»",
                                    }
                                )
                elif version and acts_by_stable:
                    s_cur = _resolve_stable(sn, ev.get("stable_step_id"))
                    if not s_cur:
                        case_conformant = False
                        if len(deviations_list) < 200:
                            deviations_list.append(
                                {
                                    "deviation_type": "unexpected_step",
                                    "case_code": cid,
                                    "from_step": sn,
                                    "to_step": "",
                                    "expected_step": "",
                                    "severity": "medium",
                                    "frequency": 1,
                                    "description": f"گام «{sn}» در مدل رسمی BPMN تعریف نشده است.",
                                }
                            )
            if case_conformant:
                conformant_cases += 1

        total_cases = len(traces)
        avg_lead_h = round(sum(lead_times) / len(lead_times), 2) if lead_times else None
        variants = [
            {"path": list(path), "case_count": cnt, "share_pct": round((cnt / max(1, total_cases)) * 100.0, 1)}
            for path, cnt in variant_counter.most_common(12)
        ]
    else:
        total_cases = sql_total_cases
        conformant_cases = sql_conformant_cases
        avg_lead_h = sql_avg_lead_h
        variants = sql_variants

    conformance_rate = round((conformant_cases / total_cases) * 100.0, 1) if total_cases > 0 else 100.0

    # Assemble all 18 KPIs per step and compute bottleneck score via active AST rule + 6-category breakdown
    rule = _load_active_rule(db, user.organization_id, process.id)
    total_vol = sum(s["volume_count"] for s in step_sql_stats.values()) or 1
    c_step_map = {str(sm.get("step_name") or ""): sm for sm in (contract_ana.get("step_metrics") or [])}

    step_results: list[dict[str, Any]] = []
    for sname, st in step_sql_stats.items():
        mapped = step_map_lookup.get(normalize_persian_text(sname))
        act_obj = acts_by_stable.get(mapped.stable_step_id) if mapped else None
        act_sla = act_obj.sla_hours if (act_obj and act_obj.sla_hours is not None and float(act_obj.sla_hours) > 0) else None
        sla_target = st["sla_target_hours"] if (st["sla_target_hours"] is not None and st["sla_target_hours"] > 0) else act_sla
        vol = max(1, st["volume_count"])
        overdue = st["overdue_count"]
        sla_breach_pct = round((overdue / vol) * 100.0, 1) if sla_target is not None or overdue > 0 else None
        sla_comp_pct = round(max(0.0, 100.0 - sla_breach_pct), 1) if sla_breach_pct is not None else None
        loops = int(step_loops.get(sname, 0))
        rework_pct = round(((st["rework_count"] + loops) / vol) * 100.0, 1)
        handoffs = int(step_handoffs.get(sname, 0))
        avg_w = st["avg_wait_hours"]
        avg_p = st["avg_processing_hours"]
        cycle_h = round((avg_w or 0.0) + (avg_p or 0.0), 2) if (avg_w is not None or avg_p is not None) else None
        flow_share = round((st["volume_count"] / total_vol) * 100.0, 1)
        cm = c_step_map.get(sname) or {}

        kpis = {
            "volume_count": st["volume_count"],
            "pending_count": st["pending_count"],
            "completed_count": st["completed_count"],
            "avg_wait_hours": avg_w,
            "median_wait_hours": st["median_wait_hours"],
            "p90_wait_hours": st["p90_wait_hours"],
            "max_wait_hours": st["max_wait_hours"],
            "avg_processing_hours": avg_p,
            "duration_hours": cycle_h if cycle_h is not None else avg_w,
            "cycle_time_hours": cycle_h,
            "lead_time_hours": avg_lead_h,
            "sla_target_hours": sla_target,
            "sla_compliance_pct": sla_comp_pct,
            "sla_breach_pct": sla_breach_pct,
            "rework_rate_pct": rework_pct,
            "loop_count": loops,
            "handoff_count": handoffs,
            "flow_share_pct": flow_share,
            "overdue_count": overdue,
            "object_metrics": cm.get("object_metrics"),
            "episodic_spike_ratio": cm.get("episodic_spike_ratio"),
            "top_assignee_share": cm.get("top_assignee_share"),
            "assignee_wait_dispersion": cm.get("assignee_wait_dispersion"),
        }
        bn_score, bn_level = _compute_bottleneck_score_for_step(kpis, rule)
        kpis["bottleneck_score"] = bn_score
        step_results.append(
            {
                "stable_step_id": mapped.stable_step_id if mapped else (act_obj.stable_step_id if act_obj else None),
                "bpmn_element_id": mapped.bpmn_element_id if mapped else (act_obj.bpmn_element_id if act_obj else None),
                "step_name": sname,
                "kpis": kpis,
                "bottleneck_score": bn_score,
                "bottleneck_level": bn_level,
            }
        )

    # Enrich every step with unified 6-category diagnostic breakdown
    if step_results:
        org_rule = load_active_bottleneck_rule(
            db,
            organization_id=user.organization_id,
            dataset_id=link.dataset_id if link else None,
            process_name=process.name,
        )
        cat_proxies = [
            {
                "step_name": sr["step_name"],
                "avg_wait_hours": sr["kpis"].get("avg_wait_hours") or 0.0,
                "p90_wait_hours": sr["kpis"].get("p90_wait_hours") or sr["kpis"].get("avg_wait_hours") or 0.0,
                "max_wait_hours": sr["kpis"].get("max_wait_hours") or 0.0,
                "sum_wait_hours": (sr["kpis"].get("avg_wait_hours") or 0.0) * max(1, sr["kpis"].get("volume_count") or 1),
                "pending_count": sr["kpis"].get("pending_count") or 0,
                "total_count": sr["kpis"].get("volume_count") or 0,
                "overdue_count": sr["kpis"].get("overdue_count") or 0,
                "sla_hours": sr["kpis"].get("sla_target_hours"),
                "sla_breach_pct": sr["kpis"].get("sla_breach_pct"),
                "rework_rate": sr["kpis"].get("rework_rate_pct") or 0.0,
                "episodic_spike_ratio": sr["kpis"].get("episodic_spike_ratio") or 1.0,
                "top_assignee_share": sr["kpis"].get("top_assignee_share") or 0.0,
                "assignee_wait_dispersion": sr["kpis"].get("assignee_wait_dispersion") or 1.0,
            }
            for sr in step_results
        ]
        score_steps_with_rule(cat_proxies, rule=org_rule)
        for sr, cp in zip(step_results, cat_proxies):
            sr["bottleneck_categories"] = cp.get("bottleneck_categories")
            sr["dominant_category"] = cp.get("dominant_category")
            sr["dominant_category_fa"] = cp.get("dominant_category_fa")
            sr["bottleneck_reasons_fa"] = cp.get("bottleneck_reasons_fa")
            sr["kpis"]["bottleneck_categories"] = cp.get("bottleneck_categories")
            sr["kpis"]["dominant_category"] = cp.get("dominant_category")
            sr["kpis"]["dominant_category_fa"] = cp.get("dominant_category_fa")

    step_results.sort(key=lambda x: x["bottleneck_score"], reverse=True)
    if only_bottlenecks:
        filtered_bn = [s for s in step_results if s["bottleneck_level"] in ("medium", "high", "critical") or float(s["bottleneck_score"] or 0) >= 35.0]
        if filtered_bn:
            step_results = filtered_bn
    for idx, sr in enumerate(step_results):
        sr["rank_order"] = idx + 1

    trans_list = [
        {"from": f, "to": t, "count": cnt}
        for (f, t), cnt in transitions.most_common(40)
    ]

    # Designed BPMN vs Actual execution comparison keyed by stableStepId (never solely display names!)
    designed_edges: list[dict[str, Any]] = []
    for fl in flows:
        s_act = acts_by_elem.get(fl.source_element_id)
        t_act = acts_by_elem.get(fl.target_element_id)
        if s_act and t_act and s_act.activity_type != "startEvent" and t_act.activity_type != "endEvent":
            designed_edges.append(
                {
                    "from_stable_step_id": s_act.stable_step_id,
                    "to_stable_step_id": t_act.stable_step_id,
                    "from_label": s_act.name,
                    "to_label": t_act.name,
                    "from_element_id": s_act.bpmn_element_id,
                    "to_element_id": t_act.bpmn_element_id,
                }
            )

    actual_transitions_stable: list[dict[str, Any]] = []
    for (f, t), cnt in transitions.most_common(60):
        f_sid = _resolve_stable(f)
        t_sid = _resolve_stable(t)
        in_bpmn = bool(f_sid and t_sid and (f_sid, t_sid) in allowed_edges)
        actual_transitions_stable.append(
            {
                "from": f,
                "to": t,
                "count": cnt,
                "from_stable_step_id": f_sid,
                "to_stable_step_id": t_sid,
                "in_designed_bpmn": in_bpmn,
            }
        )

    mapping_ambiguities: list[dict[str, Any]] = []
    seen_stable_counts: Counter[str] = Counter(m.stable_step_id for m in step_map_lookup.values() if m.stable_step_id)
    for m in step_map_lookup.values():
        if not m.is_confirmed or m.relation_cardinality != "1:1" or seen_stable_counts.get(m.stable_step_id, 0) > 1:
            mapping_ambiguities.append(
                {
                    "excel_step_name": m.excel_step_name,
                    "stable_step_id": m.stable_step_id,
                    "bpmn_step_label": m.bpmn_step_label,
                    "cardinality": m.relation_cardinality,
                    "is_confirmed": bool(m.is_confirmed),
                    "reason": "multi_mapped_or_unconfirmed",
                }
            )
    unmapped_actual = [sr["step_name"] for sr in step_results if not sr.get("stable_step_id")]
    mapped_stable_ids = {sr.get("stable_step_id") for sr in step_results if sr.get("stable_step_id")}
    unmapped_designed = [
        {"stable_step_id": a.stable_step_id, "name": a.name}
        for a in acts
        if a.activity_type not in ("startEvent", "endEvent") and a.stable_step_id not in mapped_stable_ids
    ]
    designed_vs_actual = {
        "bpmn_version_id": version.id if version else None,
        "bpmn_version_number": version.version_number if version else None,
        "designed_edges": designed_edges,
        "actual_transitions": actual_transitions_stable,
        "mapping_ambiguities": mapping_ambiguities,
        "unmapped_actual_steps": unmapped_actual,
        "unmapped_designed_steps": unmapped_designed,
        "has_ambiguity": bool(mapping_ambiguities or unmapped_actual),
    }

    # Process-level 18-KPI summary (with UI-aligned & backward-compatible aliases + nullable SLA)
    waits_all = [s["kpis"]["avg_wait_hours"] for s in step_results if s["kpis"]["avg_wait_hours"] is not None]
    slas_breach = [s["kpis"]["sla_breach_pct"] for s in step_results if s["kpis"].get("sla_breach_pct") is not None]
    overall_sla = round(100.0 - (sum(slas_breach) / len(slas_breach)), 1) if slas_breach else None
    top_bn_step = step_results[0]["step_name"] if step_results else None
    dom_var_pct = variants[0]["share_pct"] if variants else 0.0
    proc_kpis = {
        "volume_count": total_rows,
        "pending_count": sum(s["kpis"]["pending_count"] for s in step_results),
        "completed_count": sum(s["kpis"]["completed_count"] for s in step_results),
        "avg_wait_hours": round(sum(waits_all) / len(waits_all), 2) if waits_all else None,
        "max_wait_hours": max((s["kpis"]["max_wait_hours"] for s in step_results if s["kpis"]["max_wait_hours"] is not None), default=None),
        "lead_time_hours": avg_lead_h,
        "avg_lead_time_hours": avg_lead_h,
        "sla_compliance_pct": overall_sla,
        "overall_sla_compliance_pct": overall_sla,
        "sla_breach_pct": round(sum(slas_breach) / len(slas_breach), 1) if slas_breach else None,
        "rework_rate_pct": round(sum(s["kpis"]["rework_rate_pct"] for s in step_results) / max(1, len(step_results)), 1),
        "loop_count": sum(s["kpis"]["loop_count"] for s in step_results),
        "handoff_count": sum(s["kpis"]["handoff_count"] for s in step_results),
        "conformance_rate": conformance_rate,
        "bottleneck_count": sum(1 for s in step_results if s["bottleneck_level"] in ("high", "critical")),
        "top_bottleneck_step": top_bn_step,
        "dominant_variant_pct": dom_var_pct,
        "total_deviations": len(deviations_list),
    }

    # Persist Snapshot + Bottlenecks + Deviations + Evidence-backed Improvement Suggestions
    snap_summary = {
        "total_steps": len(step_results),
        "bottleneck_count": proc_kpis["bottleneck_count"],
        "deviations_count": len(deviations_list),
        "rule_name": rule.name if rule else "فرمول پیش‌فرض امتیاز گلوگاه v1.4",
        "source_provenance": source_provenance,
        "dataset_data_version": source_provenance.get("dataset_data_version"),
        "is_stale": False,
        "contract_version": {"data_dictionary": DATA_DICTIONARY_VERSION, "kpi_formula": KPI_FORMULA_VERSION},
        "overall_metrics": contract_ana.get("overall_metrics") or {},
        "ordering_report": contract_ana.get("ordering_report") or {},
        "data_quality": contract_ana.get("data_quality") or {},
        "rework_intelligence": contract_ana.get("rework_intelligence") or {},
        "organizational_analytics": contract_ana.get("organizational_analytics") or {},
        "designed_vs_actual": designed_vs_actual,
        "correlation_disclaimer_fa": "شاخص‌های آماری و ریشه‌های احتمالی صرفاً همبستگی آماری هستند مگر با لایه علیت تأییدشده ثبت شوند.",
    }
    snap = ProcessAnalysisSnapshot(
        organization_id=user.organization_id,
        process_id=process.id,
        process_version_id=version.id if version else None,
        link_id=link.id if link else None,
        dataset_id=link.dataset_id if link else None,
        source_mode=mode,
        total_rows=total_rows,
        total_cases=total_cases,
        conformance_rate=conformance_rate,
        summary_json=snap_summary,
        kpis_json=proc_kpis,
        uncomputable_metrics_json=uncomputable,
        variants_json=variants,
        transitions_json=trans_list,
        created_by=user.id,
    )
    db.add(snap)
    db.flush()

    for sr in step_results:
        db.add(
            ProcessBottleneckResult(
                organization_id=user.organization_id,
                snapshot_id=snap.id,
                stable_step_id=sr["stable_step_id"],
                bpmn_element_id=sr["bpmn_element_id"],
                step_name=sr["step_name"],
                kpis_json=sr["kpis"],
                bottleneck_score=sr["bottleneck_score"],
                bottleneck_level=sr["bottleneck_level"],
                rank_order=sr["rank_order"],
            )
        )

    for dev in deviations_list[:100]:
        db.add(
            ProcessDeviation(
                organization_id=user.organization_id,
                snapshot_id=snap.id,
                process_id=process.id,
                deviation_type=dev["deviation_type"],
                case_code=dev["case_code"],
                from_step=dev["from_step"],
                to_step=dev["to_step"],
                expected_step=dev["expected_step"],
                severity=dev["severity"],
                frequency=dev["frequency"],
                description=dev["description"],
            )
        )

    # Generate evidence-backed improvement suggestions (always status='proposed', never auto-applied!)
    suggestions_out: list[dict[str, Any]] = []
    for sr in step_results[:4]:
        k = sr["kpis"]
        if sr["bottleneck_level"] in ("high", "critical"):
            sugg = ProcessImprovementSuggestion(
                organization_id=user.organization_id,
                snapshot_id=snap.id,
                process_id=process.id,
                target_step_name=sr["step_name"],
                category="sla_and_capacity",
                title=f"کاهش صف انتظار و بازتوزیع ظرفیت در گام «{sr['step_name']}»",
                rationale=(
                    f"امتیاز گلوگاه {sr['bottleneck_score']}، تعداد پرونده باز {k['pending_count']} "
                    f"و نرخ نقض SLA معادل {k['sla_breach_pct']}% ثبت شده است."
                ),
                evidence_json={
                    "bottleneck_score": sr["bottleneck_score"],
                    "avg_wait_hours": k["avg_wait_hours"],
                    "pending_count": k["pending_count"],
                    "sla_breach_pct": k["sla_breach_pct"],
                    "correlation_only": True,
                },
                expected_impact_json={"estimated_wait_reduction_pct": 25, "estimated_sla_gain_pct": 15},
                status="proposed",
                created_by=user.id,
            )
            db.add(sugg)
            db.flush()
            suggestions_out.append(
                {
                    "id": sugg.id,
                    "target_step_name": sugg.target_step_name,
                    "title": sugg.title,
                    "rationale": sugg.rationale,
                    "evidence": sugg.evidence_json,
                    "expected_impact": sugg.expected_impact_json,
                    "status": sugg.status,
                }
            )
        if k["rework_rate_pct"] >= 10.0:
            sugg2 = ProcessImprovementSuggestion(
                organization_id=user.organization_id,
                snapshot_id=snap.id,
                process_id=process.id,
                target_step_name=sr["step_name"],
                category="rework_elimination",
                title=f"چک‌لیست پیش‌کنترل کیفیت برای کاهش دوباره‌کاری در «{sr['step_name']}»",
                rationale=f"نرخ دوباره‌کاری {k['rework_rate_pct']}% و {k['loop_count']} چرخش مجدد مشاهده شده است.",
                evidence_json={
                    "rework_rate_pct": k["rework_rate_pct"],
                    "loop_count": k["loop_count"],
                    "correlation_only": True,
                },
                expected_impact_json={"estimated_rework_drop_pct": 35},
                status="proposed",
                created_by=user.id,
            )
            db.add(sugg2)
            db.flush()
            suggestions_out.append(
                {
                    "id": sugg2.id,
                    "target_step_name": sugg2.target_step_name,
                    "title": sugg2.title,
                    "rationale": sugg2.rationale,
                    "evidence": sugg2.evidence_json,
                    "expected_impact": sugg2.expected_impact_json,
                    "status": sugg2.status,
                }
            )

    db.commit()

    # Load active analytical annotation overlays (raw vs overlay separation!)
    annotations = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.organization_id == user.organization_id,
            AnalyticalAnnotationLayer.domain == "process_intel",
            AnalyticalAnnotationLayer.target_ref_id == process.id,
            AnalyticalAnnotationLayer.status == "active",
        )
        .order_by(AnalyticalAnnotationLayer.created_at.desc())
        .all()
    )

    return {
        "snapshot_id": snap.id,
        "process_id": process.id,
        "process_version_id": version.id if version else None,
        "source_mode": mode,
        "source_provenance": source_provenance,
        "dataset_data_version": source_provenance.get("dataset_data_version"),
        "is_stale": False,
        "contract_version": {"data_dictionary": DATA_DICTIONARY_VERSION, "kpi_formula": KPI_FORMULA_VERSION},
        "total_rows": total_rows,
        "total_cases": total_cases,
        "conformance_rate": conformance_rate,
        "summary": snap.summary_json,
        "process_kpis": proc_kpis,
        "overall_metrics": contract_ana.get("overall_metrics") or {},
        "ordering_report": contract_ana.get("ordering_report") or {},
        "data_quality": contract_ana.get("data_quality") or {},
        "rework_intelligence": contract_ana.get("rework_intelligence") or {},
        "conditional_paths": contract_ana.get("conditional_paths") or {"variants": [], "branch_comparisons": []},
        "organizational_analytics": contract_ana.get("organizational_analytics") or {},
        "designed_vs_actual": designed_vs_actual,
        "uncomputable_metrics": uncomputable,
        "steps": step_results,
        "variants": variants,
        "transitions": trans_list,
        "deviations": deviations_list[:100],
        "suggestions": suggestions_out,
        "annotation_overlays": [
            {
                "id": a.id,
                "layer_type": a.layer_type,
                "version_number": a.version_number,
                "title": a.title,
                "payload": a.payload_json,
                "is_approved_causation": a.is_approved_causation,
                "approval_evidence": a.approval_evidence,
                "reason": a.reason,
                "created_at": a.created_at,
            }
            for a in annotations
        ],
    }
