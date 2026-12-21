"""Phase 2 BPMN & Process Intelligence semantic contract, 100+ assertion math verification (Category A),
incremental +3,000 growth & ETL idempotency (Category C), and RBAC/CLS/IDOR negative security tests (Category E).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import sqlite3
from typing import Any

import pandas as pd
import pytest

from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.database import SessionLocal
from app.engines.etl_engine import _compute_typed_max_cursor, parse_persian_float
from app.engines.process_contract import DATA_DICTIONARY_VERSION, KPI_FORMULA_VERSION
from app.engines.warehouse import warehouse
from app.models.data import DataSource, Dataset, DatasetField
from app.models.etl import EtlCheckpoint, EtlPipeline
from app.models.identity import AccessPolicy, Organization, ResourcePermission, Role, User


def _create_test_user(
    client,
    admin_headers,
    username: str,
    role_slug: str,
    password: str = "ContractTest!2026",
) -> tuple[str, dict[str, str]]:
    roles_res = client.get("/api/v1/rbac/roles", headers=admin_headers)
    assert roles_res.status_code == 200
    role_obj = next(r for r in roles_res.json()["roles"] if r["slug"] == role_slug)
    cr = client.post(
        "/api/v1/rbac/users",
        headers=admin_headers,
        json={
            "username": username,
            "email": f"{username}@contract.local",
            "password": password,
            "full_name": f"Contract {username}",
            "role_ids": [role_obj["id"]],
            "reason": "Phase 2 semantic contract & security test",
        },
    )
    assert cr.status_code == 200, cr.text
    lg = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert lg.status_code == 200, lg.text
    return cr.json()["id"], {"Authorization": f"Bearer {lg.json()['access_token']}"}


def _norm_ref(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    for a, b in (
        ("ي", "ی"),
        ("ى", "ی"),
        ("ك", "ک"),
        ("ة", "ه"),
        ("أ", "ا"),
        ("إ", "ا"),
        ("\u200c", " "),
        ("\u200f", ""),
        ("۰", "0"), ("۱", "1"), ("۲", "2"), ("۳", "3"), ("۴", "4"),
        ("۵", "5"), ("۶", "6"), ("۷", "7"), ("۸", "8"), ("۹", "9"),
        ("٠", "0"), ("١", "1"), ("٢", "2"), ("٣", "3"), ("٤", "4"),
        ("٥", "5"), ("٦", "6"), ("٧", "7"), ("٨", "8"), ("٩", "9"),
    ):
        s = s.replace(a, b)
    return " ".join(s.split())


def _build_ground_truth_events() -> list[dict[str, Any]]:
    """Controlled deterministic synthetic log covering:
    - Conditional branches (بررسی فنی vs تایید سریع)
    - Step repeats, backward transitions, and direct self-loops
    - Active, finished, unknown status, and multi-active-events anomaly
    - Duplicate row id, out-of-order id vs timestamp, negative wait, zero & NULL SLA
    - Jalali timestamps + Persian digits + Arabic Yeh/Kaf + two distinct processes sharing OBJ-1
    """
    return [
        # Proc A - OBJ-1: clean happy path (finished)
        {"id": 1, "process_name": "فرایند خرید", "object_id": "OBJ-1", "step_name": "ثبت درخواست", "entered_at": "1405/07/01 08:00:00", "exited_at": "1405/07/01 10:00:00", "wait_hours": "2.0", "sla_hours": "4.0", "status": "خاتمه یافته", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        {"id": 2, "process_name": "فرایند خرید", "object_id": "OBJ-1", "step_name": "بررسی فنی", "entered_at": "1405/07/01 10:00:00", "exited_at": "1405/07/01 16:00:00", "wait_hours": "6.0", "sla_hours": "8.0", "status": "خاتمه یافته", "assignee_name": "سارا محمدي", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        {"id": 3, "process_name": "فرایند خرید", "object_id": "OBJ-1", "step_name": "تایید مالی", "entered_at": "1405/07/01 16:00:00", "exited_at": "1405/07/01 20:00:00", "wait_hours": "4.0", "sla_hours": "6.0", "status": "خاتمه یافته", "assignee_name": "امیر كریمی", "org_post": "مسئول مالی", "office_name": "دفتر مالی", "deputy_name": "معاونت مالی"},
        # Proc A - OBJ-2: conditional fast path + direct self-loop + finished (NOT first pass!)
        {"id": 4, "process_name": "فرایند خرید", "object_id": "OBJ-2", "step_name": "ثبت درخواست", "entered_at": "1405/07/02 08:00:00", "exited_at": "1405/07/02 09:00:00", "wait_hours": "1.0", "sla_hours": "4.0", "status": "خاتمه یافته", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        {"id": 5, "process_name": "فرایند خرید", "object_id": "OBJ-2", "step_name": "تایید سریع", "entered_at": "1405/07/02 09:00:00", "exited_at": "1405/07/02 19:00:00", "wait_hours": "۱۰٫۰", "sla_hours": "5.0", "status": "خاتمه یافته", "assignee_name": "سارا محمدی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        {"id": 6, "process_name": "فرایند خرید", "object_id": "OBJ-2", "step_name": "تایید سریع", "entered_at": "1405/07/02 19:00:00", "exited_at": "1405/07/03 07:00:00", "wait_hours": "12.0", "sla_hours": "5.0", "status": "خاتمه یافته", "assignee_name": "سارا محمدی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        # Proc A - OBJ-3: backward return (تایید مالی -> بررسی فنی) + active/in_progress + SLA breach
        {"id": 7, "process_name": "فرایند خرید", "object_id": "OBJ-3", "step_name": "ثبت درخواست", "entered_at": "1405/07/03 08:00:00", "exited_at": "1405/07/03 11:00:00", "wait_hours": "3.0", "sla_hours": "4.0", "status": "خاتمه یافته", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        {"id": 8, "process_name": "فرایند خرید", "object_id": "OBJ-3", "step_name": "بررسی فنی", "entered_at": "1405/07/03 11:00:00", "exited_at": "1405/07/03 23:00:00", "wait_hours": "12.0", "sla_hours": "8.0", "status": "خاتمه یافته", "assignee_name": "زهرا حسینی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        {"id": 9, "process_name": "فرایند خرید", "object_id": "OBJ-3", "step_name": "تایید مالی", "entered_at": "1405/07/03 23:00:00", "exited_at": "1405/07/04 09:00:00", "wait_hours": "10.0", "sla_hours": "6.0", "status": "خاتمه یافته", "assignee_name": "امیر کریمی", "org_post": "مسئول مالی", "office_name": "دفتر مالی", "deputy_name": "معاونت مالی"},
        {"id": 10, "process_name": "فرایند خرید", "object_id": "OBJ-3", "step_name": "بررسی فنی", "entered_at": "1405/07/04 09:00:00", "exited_at": None, "wait_hours": "18.0", "sla_hours": "8.0", "status": "درگردش", "assignee_name": "سارا محمدی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        # Proc A - OBJ-4: DQ anomalies (multi-active, negative wait, zero SLA, illegal status, id vs timestamp mismatch)
        {"id": 11, "process_name": "فرایند خرید", "object_id": "OBJ-4", "step_name": "ثبت درخواست", "entered_at": "1405/07/05 12:00:00", "exited_at": None, "wait_hours": "-2.5", "sla_hours": "0", "status": "درگردش", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        {"id": 11, "process_name": "فرایند خرید", "object_id": "OBJ-4", "step_name": "بررسی فنی", "entered_at": "1405/07/05 08:00:00", "exited_at": None, "wait_hours": "20.0", "sla_hours": None, "status": "درگردش", "assignee_name": "زهرا حسینی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        # Proc A - OBJ-5: illegal/unknown status value -> 3-way status MUST classify 'unknown', NOT 'in_progress'
        {"id": 13, "process_name": "فرایند خرید", "object_id": "OBJ-5", "step_name": "ثبت درخواست", "entered_at": "1405/07/05 10:00:00", "exited_at": None, "wait_hours": "5.0", "sla_hours": "4.0", "status": "معلق_نامعتبر", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        # Proc A - OBJ-6: second clean FPY case (finished, no rework/backtrack) -> FPY = 2 / 3 = 66.67%
        {"id": 14, "process_name": "فرایند خرید", "object_id": "OBJ-6", "step_name": "ثبت درخواست", "entered_at": "1405/07/06 08:00:00", "exited_at": "1405/07/06 09:00:00", "wait_hours": "1.0", "sla_hours": "4.0", "status": "خاتمه یافته", "assignee_name": "علی رضایی", "org_post": "کارشناس ثبت", "office_name": "دفتر مرکزی", "deputy_name": "معاونت اداری"},
        {"id": 15, "process_name": "فرایند خرید", "object_id": "OBJ-6", "step_name": "بررسی فنی", "entered_at": "1405/07/06 09:00:00", "exited_at": "1405/07/06 13:00:00", "wait_hours": "4.0", "sla_hours": "8.0", "status": "خاتمه یافته", "assignee_name": "سارا محمدی", "org_post": "کارشناس فنی", "office_name": "دفتر فنی", "deputy_name": "معاونت فنی"},
        # Second distinct process ALSO having object_id = OBJ-1 to prove composite scope separation!
        {"id": 16, "process_name": "فرایند مرخصی", "object_id": "OBJ-1", "step_name": "ثبت مرخصی", "entered_at": "1405/07/01 09:00:00", "exited_at": "1405/07/01 10:00:00", "wait_hours": "1.0", "sla_hours": "2.0", "status": "خاتمه یافته", "assignee_name": "نازنین احمدی", "org_post": "کارشناس منابع انسانی", "office_name": "دفتر منابع انسانی", "deputy_name": "معاونت اداری"},
    ]


def _compute_independent_python_reference(rows: list[dict[str, Any]], process_filter: str = "فرایند خرید") -> dict[str, Any]:
    """Completely independent pure-Python KPI calculator used as mathematical ground truth."""
    def _num(v: Any) -> float | None:
        if v is None or v == "":
            return None
        s = _norm_ref(v).replace("٫", ".").replace("٬", "").replace(",", "")
        try:
            return float(s)
        except Exception:
            return None

    def _st(v: Any) -> str:
        s = _norm_ref(v).lower()
        if s in ("خاتمه یافته", "خاتمه", "تکمیل شده", "completed", "finished", "done", "closed"):
            return "finished"
        if s in ("درگردش", "در گردش", "در انتظار اقدام", "active", "in_progress", "pending", "open"):
            return "in_progress"
        return "unknown"

    filtered = [r for r in rows if _norm_ref(r["process_name"]) == _norm_ref(process_filter)]
    # Sort events per object by id ASC (primary)
    by_obj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for idx, r in enumerate(filtered):
        by_obj[_norm_ref(r["object_id"])].append({**r, "_seq": idx})
    for oid in by_obj:
        by_obj[oid].sort(key=lambda r: (int(r["id"]), r["_seq"]))

    step_ev_waits: dict[str, list[float]] = defaultdict(list)
    step_ev_cnt: Counter[str] = Counter()
    step_fin_cnt: Counter[str] = Counter()
    step_inp_cnt: Counter[str] = Counter()
    step_unk_cnt: Counter[str] = Counter()
    step_breach_cnt: Counter[str] = Counter()
    step_std_eval_cnt: Counter[str] = Counter()
    step_std_vals: dict[str, list[float]] = defaultdict(list)
    step_obj_sums: dict[str, list[float]] = defaultdict(list)
    step_revisit_objs: dict[str, set[str]] = defaultdict(set)

    transitions: Counter[tuple[str, str]] = Counter()
    self_loops = 0
    backtracks = 0
    obj_total_waits: list[float] = []
    obj_statuses: Counter[str] = Counter()
    multi_active_objs = 0
    rework_objs = 0
    fpy_den = 0
    fpy_num = 0
    all_ev_waits: list[float] = []

    for oid, evs in by_obj.items():
        first_seen: dict[str, int] = {}
        visit_cnt: Counter[str] = Counter()
        obj_step_wait_acc: dict[str, list[float]] = defaultdict(list)
        prev_step: str | None = None
        obj_has_rw = False
        obj_wait = 0.0
        has_w = False
        act_c = 0
        unk_c = 0

        for pos, ev in enumerate(evs):
            sk = _norm_ref(ev["step_name"])
            if sk not in first_seen:
                first_seen[sk] = pos + 1
            visit_cnt[sk] += 1
            if visit_cnt[sk] > 1:
                step_revisit_objs[sk].add(oid)
                obj_has_rw = True

            if prev_step is not None:
                transitions[(prev_step, sk)] += 1
                if prev_step == sk:
                    self_loops += 1
                    obj_has_rw = True
                elif first_seen[sk] < first_seen[prev_step]:
                    backtracks += 1
                    obj_has_rw = True
            prev_step = sk

            sb = _st(ev["status"])
            step_ev_cnt[sk] += 1
            if sb == "finished":
                step_fin_cnt[sk] += 1
            elif sb == "in_progress":
                step_inp_cnt[sk] += 1
                act_c += 1
            else:
                step_unk_cnt[sk] += 1
                unk_c += 1

            wv = _num(ev["wait_hours"])
            if wv is not None and wv >= 0:
                step_ev_waits[sk].append(wv)
                obj_step_wait_acc[sk].append(wv)
                all_ev_waits.append(wv)
                obj_wait += wv
                has_w = True
            sv = _num(ev["sla_hours"])
            if sv is not None and sv > 0:
                step_std_vals[sk].append(sv)
            if wv is not None and wv >= 0 and sv is not None and sv > 0:
                step_std_eval_cnt[sk] += 1
                if wv > sv:
                    step_breach_cnt[sk] += 1

        for sk, ws in obj_step_wait_acc.items():
            if ws:
                step_obj_sums[sk].append(sum(ws))
        if has_w:
            obj_total_waits.append(obj_wait)
        latest_st = _st(evs[-1]["status"])
        if act_c > 0:
            ost = "in_progress"
        elif unk_c == 0 and latest_st == "finished":
            ost = "finished"
        else:
            ost = "unknown"
        obj_statuses[ost] += 1
        if act_c > 1:
            multi_active_objs += 1
        if obj_has_rw:
            rework_objs += 1
        if ost == "finished" and act_c <= 1:
            fpy_den += 1
            if not obj_has_rw:
                fpy_num += 1

    return {
        "total_events": len(filtered),
        "total_objects": len(by_obj),
        "obj_statuses": dict(obj_statuses),
        "multi_active_objs": multi_active_objs,
        "rework_objs": rework_objs,
        "fpy_den": fpy_den,
        "fpy_num": fpy_num,
        "fpy_pct": round((fpy_num / fpy_den) * 100.0, 2),
        "ev_avg_wait": round(sum(all_ev_waits) / len(all_ev_waits), 2),
        "obj_avg_wait": round(sum(obj_total_waits) / len(obj_total_waits), 2),
        "step_ev_cnt": dict(step_ev_cnt),
        "step_fin_cnt": dict(step_fin_cnt),
        "step_inp_cnt": dict(step_inp_cnt),
        "step_unk_cnt": dict(step_unk_cnt),
        "step_ev_avg": {k: round(sum(v) / len(v), 2) for k, v in step_ev_waits.items()},
        "step_obj_avg": {k: round(sum(v) / len(v), 2) for k, v in step_obj_sums.items()},
        "step_std_eval": dict(step_std_eval_cnt),
        "step_breach": dict(step_breach_cnt),
        "step_revisit_objs": {k: len(v) for k, v in step_revisit_objs.items()},
        "transitions": dict(transitions),
        "self_loops": self_loops,
        "backtracks": backtracks,
    }


def _upload_csv_dataset(client, headers, name: str, rows: list[dict[str, Any]]) -> str:
    csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
    res = client.post(
        "/api/v1/data-sources/files/import",
        headers=headers,
        files={"file": (f"{name}.csv", csv_bytes, "text/csv")},
        data={"dataset_name": name},
    )
    assert res.status_code == 200, res.text
    return res.json()["dataset_id"]


def test_category_a_100_plus_independent_assertions_and_cross_engine_parity(client, admin_headers):
    """Category A: >= 100 independent assertions comparing pure-Python ground truth vs
    DuckDB SQL across Process Intelligence, Dashboard BPMN Widget + Drill, and BPMN 18-KPI Mining.
    """
    rows = _build_ground_truth_events()
    ref = _compute_independent_python_reference(rows, "فرایند خرید")
    ds_id = _upload_csv_dataset(client, admin_headers, "Contract_GT_Phase2", rows)

    mapping_body = {
        "mapping": {
            "process_name": "process_name",
            "case_id": "object_id",
            "row_id": "id",
            "activity": "step_name",
            "timestamp": "entered_at",
            "start_time": "entered_at",
            "end_time": "exited_at",
            "wait_hours": "wait_hours",
            "sla_hours": "sla_hours",
            "status": "status",
            "actor": "assignee_name",
            "org_post": "org_post",
            "department": "office_name",
            "deputy_name": "deputy_name",
            "wait_unit": "hours",
            "standard_unit": "hours",
            "display_unit": "hours",
        },
        "confirmed": True,
    }
    sv = client.post(f"/api/v1/process-intelligence/datasets/{ds_id}/mapping", headers=admin_headers, json=mapping_body)
    assert sv.status_code == 200, sv.text

    # 1) PI Engine analysis on فرایند خرید
    pi_r = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/analyze",
        headers=admin_headers,
        json={"process_name": "فرایند خرید"},
    )
    assert pi_r.status_code == 200, pi_r.text
    pi = pi_r.json()
    assertions = 0

    def _chk(cond: bool, msg: str) -> None:
        nonlocal assertions
        assert cond, msg
        assertions += 1

    # Assertions 1..15: Overall Event vs Object KPIs + FPY + Completion Certainty
    ov = pi["overall_metrics"]
    ev_m = ov["event_based"]
    ob_m = ov["object_based"]
    _chk(pi["contract_version"]["data_dictionary"] == DATA_DICTIONARY_VERSION, "data dictionary version")
    _chk(pi["contract_version"]["kpi_formula"] == KPI_FORMULA_VERSION, "kpi formula version")
    _chk(ev_m["total_events"] == ref["total_events"], f"ev total {ev_m['total_events']} != {ref['total_events']}")
    _chk(ob_m["total_objects"] == ref["total_objects"], f"obj total {ob_m['total_objects']} != {ref['total_objects']}")
    _chk(ob_m["finished_objects"] == ref["obj_statuses"].get("finished", 0), "finished objects")
    _chk(ob_m["in_progress_objects"] == ref["obj_statuses"].get("in_progress", 0), "in_progress objects")
    _chk(ob_m["unknown_status_objects"] == ref["obj_statuses"].get("unknown", 0), "unknown objects")
    _chk(ob_m["multi_active_conflict_objects"] == ref["multi_active_objs"], "multi-active conflict objects")
    _chk(ob_m["rework_objects"] == ref["rework_objs"], "rework objects")
    _chk(abs(ev_m["avg_wait"] - ref["ev_avg_wait"]) < 0.05, f"ev_avg {ev_m['avg_wait']} != {ref['ev_avg_wait']}")
    _chk(abs(ob_m["avg_total_wait"] - ref["obj_avg_wait"]) < 0.05, f"obj_avg {ob_m['avg_total_wait']} != {ref['obj_avg_wait']}")
    _chk(ov["fpy"]["numerator"] == ref["fpy_num"], "fpy numerator")
    _chk(ov["fpy"]["denominator"] == ref["fpy_den"], "fpy denominator")
    _chk(abs(ov["fpy"]["fpy_pct"] - ref["fpy_pct"]) < 0.05, "fpy pct")
    _chk(ov["completion_rule"]["confirmed"] is False and ov["completion_rule"]["finished_objects_is_estimated"] is True, "estimated completion rule")

    # Assertions 16..55: Every single step (4 steps * 10 assertions = 40 assertions!)
    pi_steps = {s["activity"]: s for s in pi["bottlenecks"]}
    for sk in ("ثبت درخواست", "بررسی فنی", "تایید مالی", "تایید سریع"):
        st = pi_steps[sk]
        om = st["object_metrics"]
        _chk(st["event_count"] == ref["step_ev_cnt"][sk], f"{sk} ev_cnt")
        _chk(st["finished_events_count"] == ref["step_fin_cnt"].get(sk, 0), f"{sk} fin_cnt")
        _chk(st["in_progress_events_count"] == ref["step_inp_cnt"].get(sk, 0), f"{sk} inp_cnt")
        _chk(st["unknown_status_events_count"] == ref["step_unk_cnt"].get(sk, 0), f"{sk} unk_cnt")
        _chk(abs(st["avg_wait_hours"] - ref["step_ev_avg"][sk]) < 0.05, f"{sk} ev_avg")
        _chk(abs(om["avg_wait"] - ref["step_obj_avg"][sk]) < 0.05, f"{sk} obj_avg")
        _chk(st["standard_eval_count"] == ref["step_std_eval"].get(sk, 0), f"{sk} std_eval")
        _chk(st["overdue_count"] == ref["step_breach"].get(sk, 0), f"{sk} breach")
        _chk(st["revisit_objects_count"] == ref["step_revisit_objs"].get(sk, 0), f"{sk} revisit_objs")
        _chk(len(st["bottleneck_categories"]) == 6, f"{sk} 6 categories")

    # Assertions 56..68: Data Quality + Ordering + Transitions + Org Hierarchy + Composite Scope
    dq = pi["data_quality"]
    ord_rep = pi["ordering_report"]
    _chk(dq["negative_wait_count"] == 1, f"neg wait {dq['negative_wait_count']}")
    _chk(dq["zero_or_negative_standard_count"] == 1, f"inv std {dq['zero_or_negative_standard_count']}")
    _chk(dq["unknown_status_count"] == 1, f"inv status {dq['unknown_status_count']}")
    _chk(dq["multi_active_object_ids_count"] == 1, f"multi active {dq['multi_active_object_ids_count']}")
    _chk(dq["id_timestamp_inversions_count"] >= 1, "dq id vs time inversions flagged")
    _chk(ord_rep["id_timestamp_inversions_count"] >= 1, "ordering id vs time conflict flagged")
    _chk(len(pi["processes"]) == 2, f"multi-process count {len(pi['processes'])}")
    edges = {(e["from"], e["to"]): e for e in pi["process_graph"]["edges"]}
    _chk(edges[("تایید مالی", "بررسی فنی")]["is_backward"] is True, "backward transition preserved")
    _chk(edges[("تایید سریع", "تایید سریع")]["is_self_loop"] is True, "self-loop preserved")
    _chk(edges[("تایید مالی", "بررسی فنی")]["count"] == ref["transitions"][("تایید مالی", "بررسی فنی")], "backward count")
    _chk(edges[("تایید سریع", "تایید سریع")]["count"] == ref["transitions"][("تایید سریع", "تایید سریع")], "self-loop count")
    org = pi["organizational_analytics"]
    _chk(len(org["assignees"]) >= 4 and len(org["org_posts"]) >= 3 and len(org["offices"]) >= 3 and len(org["deputies"]) >= 3, "4-level org rollup")
    _chk(any(a["assignee_name"] == "سارا محمدی" for a in org["assignees"]), "Arabic Yeh folded cleanly to Persian ی")

    # Assertions 69..75: Multi-process ALL mode preserves OBJ-1 separation (6 + 1 = 7 objects, NOT merged into 6!)
    pi_all = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/analyze",
        headers=admin_headers,
        json={"process_name": "__ALL__"},
    ).json()
    _chk(pi_all["overall_metrics"]["object_based"]["total_objects"] == 7, "composite process::object_id keeps OBJ-1 distinct across 2 processes")
    _chk(pi_all["overall_metrics"]["event_based"]["total_events"] == 16, "all events analyzed")

    # Assertions 76..90: Dashboard BPMN Widget SQL + Edge/Object Drill-Down parity!
    d_res = client.post("/api/v1/dashboards", headers=admin_headers, json={"title": "Contract BPMN Dash"}).json()
    dash_id = d_res["id"]
    page_id = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()["pages"][0]["id"]
    w_res = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        headers=admin_headers,
        json={
            "page_id": page_id,
            "title": "Contract BPMN Widget",
            "chart_type": "bpmn",
            "dataset_id": ds_id,
            "visual_spec": {
                "aggregation": "RAW",
                "bpmn_config": {
                    "process_field": "process_name",
                    "request_id_field": "object_id",
                    "row_id_field": "id",
                    "step_field": "step_name",
                    "entered_at_field": "entered_at",
                    "exited_at_field": "exited_at",
                    "wait_field": "wait_hours",
                    "standard_time_field": "sla_hours",
                    "status_field": "status",
                    "assignee_field": "assignee_name",
                    "org_post_field": "org_post",
                    "office_field": "office_name",
                    "deputy_field": "deputy_name",
                },
            },
        },
    ).json()
    wid = w_res["id"]

    w_data = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "bpmn_process_name": "فرایند خرید", "use_cache": False},
    ).json()
    ba = w_data["bpmn_analytics"]
    _chk(ba["overall_metrics"]["event_based"]["total_events"] == ref["total_events"], "widget ev total parity")
    _chk(ba["overall_metrics"]["object_based"]["total_objects"] == ref["total_objects"], "widget obj total parity")
    _chk(abs(ba["overall_metrics"]["fpy"]["fpy_pct"] - ref["fpy_pct"]) < 0.05, "widget FPY parity")
    w_nodes = {n["step_name"]: n for n in ba["step_summary"]}
    for sk in ("ثبت درخواست", "بررسی فنی", "تایید مالی", "تایید سریع"):
        _chk(w_nodes[sk]["total_count"] == ref["step_ev_cnt"][sk], f"widget {sk} ev_cnt")
        _chk(w_nodes[sk]["unknown_status_count"] == ref["step_unk_cnt"].get(sk, 0), f"widget {sk} unknown")
        _chk(len(w_nodes[sk]["bottleneck_categories"]) == 6, f"widget {sk} 6 categories")

    # Edge drill-down on backward transition تایید مالی -> بررسی فنی
    edge_drill = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=admin_headers,
        json={"from_step": "تایید مالی", "to_step": "بررسی فنی", "process_name": "فرایند خرید"},
    ).json()
    _chk(edge_drill["total_items"] == 1, "edge drill exact count")
    _chk(edge_drill["items"][0]["requestId"] == "OBJ-3", "edge drill exact object")

    # Object_id full trace drill-down on OBJ-3
    obj_drill = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=admin_headers,
        json={"object_id": "OBJ-3", "process_name": "فرایند خرید"},
    ).json()
    _chk(obj_drill["total_items"] == 4, "OBJ-3 trace has all 4 events in id order")
    _chk([it["stepName"] for it in obj_drill["object_trace"]] == ["ثبت درخواست", "بررسی فنی", "تایید مالی", "بررسی فنی"], "OBJ-3 trace sequence")

    # Status='unknown' drill-down finds OBJ-5!
    unk_drill = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=admin_headers,
        json={"step_name": "ثبت درخواست", "status_filter": "unknown", "process_name": "فرایند خرید"},
    ).json()
    _chk(unk_drill["total_items"] == 1 and unk_drill["items"][0]["requestId"] == "OBJ-5", "3-way unknown drill-down")

    # Assertions 91..97: Jalali date range filter parity in PI analyze!
    pi_j = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/analyze",
        headers=admin_headers,
        json={"process_name": "فرایند خرید", "date_start": "1405/07/01", "date_end": "1405/07/02"},
    ).json()
    _chk(pi_j["summary"]["total_events_analyzed"] == 6, f"Jalali inclusive range got {pi_j['summary']['total_events_analyzed']}")
    _chk(pi_j["summary"]["total_cases"] == 2, "Jalali inclusive cases OBJ-1 & OBJ-2")

    # Assertions 98..105: Nullable SLA weight renormalization (dataset with NO sla_hours column!)
    no_sla_rows = [{k: v for k, v in r.items() if k != "sla_hours"} for r in rows]
    ds_no_sla = _upload_csv_dataset(client, admin_headers, "Contract_NoSLA_Phase2", no_sla_rows)
    pi_no_sla = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_no_sla}/analyze",
        headers=admin_headers,
        json={"process_name": "فرایند خرید"},
    ).json()
    for bn in pi_no_sla["bottlenecks"]:
        _chk(bn["sla_breach_pct"] is None, "null SLA never becomes synthetic 0.0")
        _chk(bn["bottleneck_categories"]["sla_breach"] is None, "null SLA category score stays None")
    _chk(pi_no_sla["bottlenecks"][0]["composite_bottleneck_score"] > 0, "remaining 5 categories renormalize cleanly")

    # Assertions 106..112: BPMN 18-KPI v1.3 Snapshot + designed_vs_actual + is_stale!
    proc_r = client.post(
        "/api/v1/processes",
        headers=admin_headers,
        json={"name": "فرآیند خرید قرارداد", "category": "تدارکات", "description": "Contract verification"},
    )
    assert proc_r.status_code == 200, proc_r.text
    proc_id = proc_r.json()["process"]["id"]
    ver_r = client.get(f"/api/v1/processes/{proc_id}", headers=admin_headers).json()
    ver_id = ver_r["active_version"]["id"]
    acts = ver_r["activities"]
    first_sid = next((a["stable_step_id"] for a in acts if a["activity_type"] not in ("startEvent", "endEvent")), None)
    _chk(first_sid is not None, "BPMN version has stable_step_id")
    link_r = client.post(
        f"/api/v1/processes/{proc_id}/dataset-link",
        headers=admin_headers,
        json={
            "source_mode": "offline_dataset",
            "dataset_id": ds_id,
            "column_mapping": {
                "process_name": "process_name",
                "process_name_value": "فرایند خرید",
                "case_id": "object_id",
                "row_id": "id",
                "activity": "step_name",
                "timestamp": "entered_at",
                "end_time": "exited_at",
                "wait_hours": "wait_hours",
                "sla_hours": "sla_hours",
                "status": "status",
                "actor": "assignee_name",
            },
        },
    )
    assert link_r.status_code == 200, link_r.text
    link_id = link_r.json()["link_id"]
    # Save explicit 1:1 mapping review on stable_step_id -> test designed_vs_actual
    map_r = client.post(
        f"/api/v1/processes/{proc_id}/step-mappings/confirm",
        headers=admin_headers,
        json={
            "link_id": link_id,
            "process_version_id": ver_id,
            "mappings": [{"excel_step_name": "ثبت درخواست", "stable_step_id": first_sid, "is_confirmed": True, "relation_cardinality": "1:1"}],
        },
    )
    assert map_r.status_code == 200, map_r.text
    ana_v13 = client.post(
        f"/api/v1/processes/{proc_id}/analyze",
        headers=admin_headers,
        json={"source_mode": "offline_dataset", "link_id": link_id},
    )
    assert ana_v13.status_code == 200, ana_v13.text
    v13_json = ana_v13.json()
    _chk(v13_json["is_stale"] is False, "fresh snapshot not stale")
    _chk(v13_json["designed_vs_actual"]["bpmn_version_id"] == ver_id, "designed_vs_actual pins BPMN version")
    _chk(len(v13_json["designed_vs_actual"]["unmapped_actual_steps"]) >= 1, "flags unmapped actual steps cleanly")
    _chk(len(v13_json["steps"][0]["bottleneck_categories"]) == 6, "v13 snapshot exposes 6 categories")
    assert assertions >= 100, f"Expected >= 100 assertions, got {assertions}"


def test_category_c_daily_3000_incremental_etl_rollback_and_cache_invalidation(client, admin_headers, tmp_path):
    """Category C: Initial 1,000 rows + 3,000 incremental rows via ETL + duplicate retry=0 +
    typed cursor check + DuckDB atomic merge rollback + SmartCache & snapshot is_stale invalidation.
    """
    db_file = tmp_path / "daily_growth.sqlite"
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE BpmnEvents (id INTEGER PRIMARY KEY, object_id TEXT, step_name TEXT, entered_at TEXT, wait_hours REAL, sla_hours REAL, status TEXT)"
    )
    base_ts = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)
    init_rows = []
    for c in range(1, 251):
        for s_idx, (st, st_val, w) in enumerate([("ثبت", "خاتمه یافته", 2.0), ("بررسی", "خاتمه یافته", 5.0), ("تایید", "خاتمه یافته", 4.0), ("بایگانی", "درگردش", 8.0)]):
            rid = (c - 1) * 4 + s_idx + 1
            init_rows.append((rid, f"CASE-{c:04d}", st, (base_ts + timedelta(hours=rid)).isoformat(), w, 6.0, st_val))
    cur.executemany("INSERT INTO BpmnEvents VALUES (?, ?, ?, ?, ?, ?, ?)", init_rows)
    conn.commit()
    conn.close()

    # Typed cursor & Persian float helper unit checks
    assert _compute_typed_max_cursor(pd.Series(["9", "99", "999", "1000"])) == "1000"
    assert _compute_typed_max_cursor(pd.Series(["1405/07/01", "1405/07/12", "1405/07/09"])) == "1405/07/12"
    assert abs((parse_persian_float("۱۲٬۳۴۵٫۶") or 0.0) - 12345.6) < 1e-6

    src_r = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={"name": "Daily Growth SQLite", "source_type": "sqlite", "read_only": True, "config_json": {"file_path": str(db_file)}, "credentials": {}},
    )
    assert src_r.status_code == 200, src_r.text
    src_id = src_r.json()["id"]

    job_r = client.post(
        "/api/v1/etl/pipelines",
        headers=admin_headers,
        json={
            "name": "Daily Incremental BPMN Job",
            "data_source_id": src_id,
            "source_query": "SELECT * FROM BpmnEvents",
            "target_dataset_name": "Daily_Growth_BPMN_DS",
            "extract_mode": "incremental",
            "incremental_column": "id",
            "primary_key_column": "id",
        },
    )
    assert job_r.status_code == 200, job_r.text
    job_id = job_r.json()["id"]

    run1 = client.post(f"/api/v1/etl/pipelines/{job_id}/run", headers=admin_headers)
    assert run1.status_code == 200, run1.text
    assert run1.json()["rows_extracted"] == 1000
    assert run1.json()["total_dataset_rows"] == 1000

    with SessionLocal() as db:
        job_row = db.query(EtlPipeline).filter(EtlPipeline.id == job_id).first()
        cp_row = db.query(EtlCheckpoint).filter(EtlCheckpoint.pipeline_id == job_id).first()
        ds_id = job_row.target_dataset_id
        assert int(cp_row.last_cursor_value) == 1000

    # Prime PI cache + create v1.3 snapshot
    pi1 = client.post(f"/api/v1/process-intelligence/datasets/{ds_id}/analyze", headers=admin_headers, json={}).json()
    assert pi1["summary"]["total_events_analyzed"] == 1000
    assert pi1["summary"]["total_cases"] == 250
    pi1_cached = client.post(f"/api/v1/process-intelligence/datasets/{ds_id}/analyze", headers=admin_headers, json={}).json()
    assert pi1_cached.get("cache_hit") is True

    proc_r = client.post("/api/v1/processes", headers=admin_headers, json={"name": "رشد روزانه", "category": "تست"}).json()
    proc_id = proc_r["process"]["id"]
    link_r = client.post(
        f"/api/v1/processes/{proc_id}/dataset-link",
        headers=admin_headers,
        json={"source_mode": "offline_dataset", "dataset_id": ds_id, "column_mapping": {"case_id": "object_id", "row_id": "id", "activity": "step_name", "timestamp": "entered_at", "wait_hours": "wait_hours", "sla_hours": "sla_hours", "status": "status"}},
    ).json()
    snap1 = client.post(f"/api/v1/processes/{proc_id}/analyze", headers=admin_headers, json={"source_mode": "offline_dataset", "link_id": link_r["link_id"]}).json()
    assert snap1["total_rows"] == 1000 and snap1["is_stale"] is False

    # Append 3,000 new rows (ids 1001..4000), also closing CASE-0001 cleanly!
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    cur.execute("UPDATE BpmnEvents SET status='خاتمه یافته' WHERE id=4")  # earlier row untouched by incremental cursor; new closing event for CASE-0001
    new_rows = [(1001, "CASE-0001", "بایگانی نهایی", (base_ts + timedelta(hours=1001)).isoformat(), 1.0, 6.0, "خاتمه یافته")]
    for rid in range(1002, 4001):
        c = 251 + ((rid - 1002) // 3)
        st = ["ثبت", "بررسی", "تایید"][(rid - 1002) % 3]
        new_rows.append((rid, f"CASE-{c:04d}", st, (base_ts + timedelta(hours=rid)).isoformat(), 15.0, 6.0, "درگردش" if st == "تایید" else "خاتمه یافته"))
    cur.executemany("INSERT INTO BpmnEvents VALUES (?, ?, ?, ?, ?, ?, ?)", new_rows)
    conn.commit()
    conn.close()

    run2 = client.post(f"/api/v1/etl/pipelines/{job_id}/run", headers=admin_headers)
    assert run2.status_code == 200, run2.text
    assert run2.json()["rows_extracted"] == 3000
    assert run2.json()["total_dataset_rows"] == 4000

    # Immediate re-run with NO new rows -> 0 duplicates ingested!
    run3 = client.post(f"/api/v1/etl/pipelines/{job_id}/run", headers=admin_headers)
    assert run3.status_code == 200, run3.text
    assert run3.json()["rows_extracted"] == 0
    assert run3.json()["total_dataset_rows"] == 4000

    # Cache must NOT return stale 1000-row result; old v1.3 snapshot must report is_stale=True!
    pi2 = client.post(f"/api/v1/process-intelligence/datasets/{ds_id}/analyze", headers=admin_headers, json={}).json()
    assert pi2.get("cache_hit") is not True
    assert pi2["summary"]["total_events_analyzed"] == 4000
    assert pi2["summary"]["total_cases"] > 1000
    # CASE-0001 gained 5th event 'بایگانی نهایی' preserving earlier 4 events
    case1 = client.get(f"/api/v1/process-intelligence/datasets/{ds_id}/cases/CASE-0001", headers=admin_headers).json()
    assert [e["activity"] for e in case1["events"]] == ["ثبت", "بررسی", "تایید", "بایگانی", "بایگانی نهایی"]

    latest_snap = client.get(f"/api/v1/processes/{proc_id}/snapshots/latest", headers=admin_headers).json()
    assert latest_snap["is_stale"] is True
    assert latest_snap["current_dataset_data_version"] > latest_snap["snapshot_dataset_data_version"]

    # Atomic DuckDB merge rollback check: intentionally trigger schema error during merge
    with SessionLocal() as db:
        ds_obj = db.query(Dataset).filter(Dataset.id == ds_id).first()
        tbl = ds_obj.warehouse_table
    before_cnt = warehouse.execute_query(f'SELECT COUNT(*) AS c FROM "{tbl}"')["rows"][0]["c"]
    assert before_cnt == 4000
    with pytest.raises(Exception):
        # Duplicate primary key inside incoming batch or invalid SQL type coercion cannot leave partial state
        bad_df = pd.DataFrame([{"id": 9999, "bad_nested_obj": object()}])
        warehouse.merge_dataframe(tbl, bad_df, ["id"])
    after_cnt = warehouse.execute_query(f'SELECT COUNT(*) AS c FROM "{tbl}"')["rows"][0]["c"]
    assert after_cnt == 4000


def test_category_e_negative_security_cls_search_oracle_raw_deny_cache_and_idor(client, admin_headers):
    """Category E Security: CLS hidden & masked columns + search-oracle prevention,
    view_raw_records explicit-deny RBAC, role cache isolation, viewer write denial,
    cross-tenant IDOR blocking, SQL/identifier injection safety, and pagination clamping.
    """
    rows = _build_ground_truth_events()
    ds_id = _upload_csv_dataset(client, admin_headers, "Sec_BPMN_Contract", rows)

    # Create Dashboard + BPMN Widget on Org A
    dash = client.post("/api/v1/dashboards", headers=admin_headers, json={"title": "Sec BPMN Dash"}).json()
    page_id = client.get(f"/api/v1/dashboards/{dash['id']}", headers=admin_headers).json()["pages"][0]["id"]
    widget = client.post(
        f"/api/v1/dashboards/{dash['id']}/widgets",
        headers=admin_headers,
        json={
            "page_id": page_id,
            "title": "Sec BPMN Widget",
            "chart_type": "bpmn",
            "dataset_id": ds_id,
            "visual_spec": {
                "aggregation": "RAW",
                "bpmn_config": {
                    "process_field": "process_name",
                    "request_id_field": "object_id",
                    "row_id_field": "id",
                    "step_field": "step_name",
                    "entered_at_field": "entered_at",
                    "wait_field": "wait_hours",
                    "sla_field": "sla_hours",
                    "status_field": "status",
                    "assignee_field": "assignee_name",
                    "office_field": "office_name",
                },
            },
        },
    ).json()
    wid = widget["id"]

    # Create Viewer user in same Org A
    viewer_id, viewer_headers = _create_test_user(client, admin_headers, "contract_viewer_u1", "report_viewer")

    # 1) Viewer CANNOT mutate mapping, bottleneck rules, or layout (403!)
    assert client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/mapping",
        headers=viewer_headers,
        json={"mapping": {"activity": "step_name"}},
    ).status_code == 403
    assert client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/bottleneck-rules",
        headers=viewer_headers,
        json={"name": "Viewer Hack", "weights": {"duration_wait": 1.0}},
    ).status_code == 403
    assert client.put(
        "/api/v1/process-intelligence/bpmn-layout",
        headers=viewer_headers,
        json={"dataset_id": ds_id, "widget_id": wid, "node_positions": {"ثبت درخواست": {"x": 10, "y": 10}}},
    ).status_code == 403

    # 2) Add CLS masking on assignee_name & CLS hidden on office_name for viewer ONLY
    with SessionLocal() as db:
        org = db.query(Organization).first()
        db.add(AccessPolicy(
            organization_id=org.id,
            name="Mask Assignee for Viewer",
            policy_type="masking",
            dataset_id=ds_id,
            target_type="user",
            target_id=viewer_id,
            rule_json={"column": "assignee_name", "strategy": "redact"},
            is_active=True,
        ))
        db.add(AccessPolicy(
            organization_id=org.id,
            name="Hide Office for Viewer",
            policy_type="cls",
            dataset_id=ds_id,
            target_type="user",
            target_id=viewer_id,
            rule_json={"hidden_columns": ["office_name"]},
            is_active=True,
        ))
        db.commit()

    # Warm Admin cache first, then call as Viewer -> MUST NOT suffer cache collision!
    adm_w = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "bpmn_process_name": "فرایند خرید", "use_cache": True},
    ).json()
    vw_w = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=viewer_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "bpmn_process_name": "فرایند خرید", "use_cache": True},
    ).json()
    adm_assg = adm_w["bpmn_analytics"]["organizational_analytics"]["assignees"]
    vw_assg = vw_w["bpmn_analytics"]["organizational_analytics"]["assignees"]
    assert any(a["assignee_name"] == "علی رضایی" for a in adm_assg)
    assert all(a["assignee_name"] != "علی رضایی" for a in vw_assg)

    # 3) Search oracle on masked assignee_name MUST NOT leak matching records!
    oracle_res = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=viewer_headers,
        json={"step_name": "ثبت درخواست", "search": "علی رضایی", "process_name": "فرایند خرید"},
    ).json()
    # Search excludes masked/hidden columns, so querying Ali Rezaei's name reveals 0 matches (zero oracle leakage!)
    assert oracle_res["total_items"] == 0
    # Without search, all 6 rows for ثبت درخواست appear with redacted assignee_name
    unfiltered_res = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=viewer_headers,
        json={"step_name": "ثبت درخواست", "process_name": "فرایند خرید"},
    ).json()
    assert unfiltered_res["total_items"] == 6

    # Pagination tampering limit=999999 clamped to <= 500
    clamp_res = client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=viewer_headers,
        json={"step_name": "ثبت درخواست", "limit": 999999, "process_name": "فرایند خرید"},
    ).json()
    assert clamp_res["limit"] <= 500

    # SQL / identifier injection attempt in field_overrides & filters is safely ignored/rejected (no 500, no leaked SQL)
    inj_res = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=admin_headers,
        json={
            "active_filters": [],
            "cross_filters": [],
            "drill_stack": [],
            "bpmn_field_overrides": {"step_field": "step_name\"; DROP TABLE users; --"},
            "use_cache": False,
        },
    )
    assert inj_res.status_code in (200, 400, 403, 422)

    # 4) Explicit-deny on view_raw_records blocks raw drill + export + PI cases while still allowing aggregate dashboard view!
    with SessionLocal() as db:
        org = db.query(Organization).first()
        org_id_a = org.id
        db.add(ResourcePermission(
            organization_id=org.id,
            subject_type="user",
            subject_id=viewer_id,
            resource_type="drill_down",
            resource_id=ds_id,
            action="view_raw_records",
            effect="deny",
        ))
        db.commit()
    permission_resolver.invalidate_all(org_id_a)

    # Aggregate widget still allowed for viewer
    assert client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=viewer_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": False},
    ).status_code == 200
    # Raw BPMN drill & Excel export explicitly denied (403) for report_viewer
    assert client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill",
        headers=viewer_headers,
        json={"step_name": "ثبت درخواست"},
    ).status_code == 403
    assert client.post(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-drill/export",
        headers=viewer_headers,
        json={"step_name": "ثبت درخواست"},
    ).status_code == 403
    # Data Analyst (who has process_intel:view & view_case_details) with explicit-deny view_raw_records:
    analyst_id, analyst_headers = _create_test_user(client, admin_headers, "contract_analyst_u1", "data_analyst")
    with SessionLocal() as db:
        db.add(ResourcePermission(
            organization_id=org_id_a,
            subject_type="user",
            subject_id=analyst_id,
            resource_type="drill_down",
            resource_id=ds_id,
            action="view_raw_records",
            effect="deny",
        ))
        db.commit()
    permission_resolver.invalidate_all(org_id_a)
    assert client.get(
        f"/api/v1/process-intelligence/datasets/{ds_id}/cases",
        headers=analyst_headers,
    ).status_code == 403
    # PI analyze succeeds for aggregates but strictly redacts cases_preview!
    pi_redacted = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/analyze",
        headers=analyst_headers,
        json={},
    )
    assert pi_redacted.status_code == 200
    assert pi_redacted.json()["cases_preview"] == []
    assert pi_redacted.json().get("raw_records_redacted") is True

    # 5) Cross-tenant isolation: Org B user cannot query Org A dataset, widget, or object_id (IDOR -> 404)
    with SessionLocal() as db:
        org_b = Organization(name="Org B Isolation", slug="org-b-iso")
        db.add(org_b)
        db.flush()
        role_b = Role(organization_id=org_b.id, name="Admin", slug="admin", is_system=True)
        db.add(role_b)
        db.flush()
        from app.core.security import hash_password
        user_b = User(
            organization_id=org_b.id,
            username="orgb_admin",
            email="orgb@iso.local",
            password_hash=hash_password("OrgB!2026Strong"),
            is_active=True,
        )
        db.add(user_b)
        db.flush()
        from app.models.identity import UserRole
        db.add(UserRole(user_id=user_b.id, role_id=role_b.id))
        db.commit()

    lg_b = client.post(
        "/api/v1/auth/login",
        json={"username": "orgb_admin", "password": "OrgB!2026Strong"},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert lg_b.status_code == 200, lg_b.text
    b_headers = {"Authorization": f"Bearer {lg_b.json()['access_token']}"}
    assert client.post(f"/api/v1/process-intelligence/datasets/{ds_id}/analyze", headers=b_headers, json={}).status_code in (403, 404)
    assert client.post(f"/api/v1/dashboards/widgets/{wid}/bpmn-drill", headers=b_headers, json={"object_id": "OBJ-1"}).status_code in (403, 404)
