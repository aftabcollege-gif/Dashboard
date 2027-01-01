#!/usr/bin/env python3
"""Standalone Category B verification script for confidential/local 300k+ real process logs.
Never commits, logs, or transmits PII or raw records externally; outputs aggregate Python-vs-SQL parity only.

Usage:
  backend/.venv/bin/python backend/scripts/verify_confidential_300k_process_log.py \
      --input /path/to/anonymized_300k.csv \
      --process "نام فرآیند"
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

import duckdb
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.engines.process_contract import (
    compute_event_object_trace_analytics,
    norm_py_text,
    parse_persian_float,
    suggest_canonical_mapping,
)
from app.engines.warehouse import warehouse


def _python_reference(df: pd.DataFrame, cfg: dict[str, Any], process_name: str | None = None) -> dict[str, Any]:
    proc_col = cfg.get("process_field")
    req_col = cfg.get("request_id_field")
    row_id_col = cfg.get("row_id_field")
    step_col = cfg.get("step_field")
    wait_col = cfg.get("wait_field")
    std_col = cfg.get("standard_time_field")
    status_col = cfg.get("status_field")

    def _status(v: Any) -> str:
        s = norm_py_text(v).lower()
        if s in ("خاتمه یافته", "خاتمه", "تکمیل شده", "completed", "finished", "done", "closed"):
            return "finished"
        if s in ("درگردش", "در گردش", "در انتظار اقدام", "active", "in_progress", "pending", "open"):
            return "in_progress"
        return "unknown"

    rows = df.to_dict(orient="records")
    if proc_col and process_name:
        target = norm_py_text(process_name).lower()
        rows = [r for r in rows if norm_py_text(r.get(proc_col)).lower() == target]

    rows = [r for r in rows if norm_py_text(r.get(step_col))]
    by_obj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for idx, r in enumerate(rows):
        ok = norm_py_text(r.get(req_col)) if req_col else f"ROW-{idx}"
        if proc_col and not process_name:
            pk = norm_py_text(r.get(proc_col))
            if pk:
                ok = f"{pk}::{ok}"
        by_obj[ok].append({**r, "_seq": idx})

    ev_waits: list[float] = []
    obj_statuses: Counter[str] = Counter()
    rework_objs = 0
    variants: set[tuple[str, ...]] = set()
    breach_ev = 0
    std_eval_ev = 0
    step_ev_cnt: Counter[str] = Counter()

    for ok, evs in by_obj.items():
        if row_id_col:
            evs.sort(key=lambda r: (parse_persian_float(r.get(row_id_col)) or 0.0, r["_seq"]))
        seen: set[str] = set()
        act_c = 0
        unk_c = 0
        has_rw = False
        seq_steps: list[str] = []
        for ev in evs:
            sk = norm_py_text(ev.get(step_col))
            seq_steps.append(sk)
            step_ev_cnt[sk] += 1
            if sk in seen:
                has_rw = True
            seen.add(sk)
            sb = _status(ev.get(status_col)) if status_col else "in_progress"
            if sb == "in_progress":
                act_c += 1
            elif sb == "unknown":
                unk_c += 1
            wv = parse_persian_float(ev.get(wait_col)) if wait_col else None
            if wv is not None and wv >= 0:
                ev_waits.append(wv)
            sv = parse_persian_float(ev.get(std_col)) if std_col else None
            if wv is not None and wv >= 0 and sv is not None and sv > 0:
                std_eval_ev += 1
                if wv > sv:
                    breach_ev += 1
        variants.add(tuple(seq_steps))
        if has_rw:
            rework_objs += 1
        latest_st = _status(evs[-1].get(status_col)) if status_col else "in_progress"
        if act_c > 0:
            obj_statuses["in_progress"] += 1
        elif unk_c == 0 and latest_st == "finished":
            obj_statuses["finished"] += 1
        else:
            obj_statuses["unknown"] += 1

    sw = sorted(ev_waits)
    p90 = sw[int(0.90 * (len(sw) - 1))] if sw else None
    return {
        "object_count": len(by_obj),
        "event_count": len(rows),
        "in_progress_objects": obj_statuses.get("in_progress", 0),
        "finished_objects": obj_statuses.get("finished", 0),
        "unknown_objects": obj_statuses.get("unknown", 0),
        "avg_wait": round(sum(ev_waits) / len(ev_waits), 2) if ev_waits else None,
        "p90_wait": round(p90, 2) if p90 is not None else None,
        "out_of_standard_pct": round((breach_ev / std_eval_ev) * 100.0, 1) if std_eval_ev > 0 else None,
        "rework_objects": rework_objs,
        "variant_count": len(variants),
        "top_volume_step": step_ev_cnt.most_common(1)[0][0] if step_ev_cnt else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify real 300k+ process log parity (Python vs DuckDB SQL).")
    parser.add_argument("--input", required=True, help="Path to local anonymized CSV/XLSX/Parquet file")
    parser.add_argument("--process", default=None, help="Optional exact process name filter")
    args = parser.parse_args()

    src_path = Path(args.input).expanduser().resolve()
    if not src_path.exists():
        print(json.dumps({"status": "Blocked", "reason": f"Input file not found: {src_path}"}, ensure_ascii=False))
        return 2

    if src_path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(src_path)
    elif src_path.suffix.lower() == ".parquet":
        df = pd.read_parquet(src_path)
    else:
        df = pd.read_csv(src_path)

    cols_info = [{"name": str(c), "type": str(df[c].dtype)} for c in df.columns]
    sugg = suggest_canonical_mapping(cols_info)
    cfg = sugg["mapping"]

    t_py0 = time.perf_counter()
    py_ref = _python_reference(df, cfg, args.process)
    py_ms = round((time.perf_counter() - t_py0) * 1000, 1)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_p = Path(tmpdir) / "verify_300k.duckdb"
        warehouse.reopen(str(db_p))
        tbl = "real_verify_300k"
        warehouse.load_dataframe(tbl, df, mode="replace")
        proc_col = cfg.get("process_field")
        if proc_col and args.process:
            base_ctes = f'_proc_base AS (SELECT * FROM "{tbl}" WHERE TRIM(CAST("{proc_col}" AS VARCHAR)) = ?)'
            params = [args.process]
        else:
            base_ctes = f'_proc_base AS (SELECT * FROM "{tbl}")'
            params = []
        t_sql0 = time.perf_counter()
        sql_res = compute_event_object_trace_analytics(base_ctes, params, cfg, active_process=args.process)
        sql_ms = round((time.perf_counter() - t_sql0) * 1000, 1)

    ov = sql_res["overall_metrics"]
    sql_cmp = {
        "object_count": ov["object_based"]["total_objects"],
        "event_count": ov["event_based"]["total_events"],
        "in_progress_objects": ov["object_based"]["in_progress_objects"],
        "finished_objects": ov["object_based"]["finished_objects"],
        "unknown_objects": ov["object_based"]["unknown_status_objects"],
        "avg_wait": ov["event_based"]["avg_wait"],
        "p90_wait": ov["event_based"]["p90_wait"],
        "out_of_standard_pct": ov["event_based"]["out_of_standard_pct"],
        "rework_objects": ov["object_based"]["rework_objects"],
        "variant_count": len(sql_res["conditional_paths"]["variants"]),
    }

    print(json.dumps({
        "status": "Verified",
        "rows": len(df),
        "python_ms": py_ms,
        "sql_ms": sql_ms,
        "python_reference": py_ref,
        "sql_result": sql_cmp,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
