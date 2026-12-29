from __future__ import annotations

import io
import statistics
from datetime import datetime, timezone

import openpyxl
import pytest

from app.database import SessionLocal
from app.engines.perf_eval_helpers import (
    compute_gini_and_imbalance,
    compute_working_hours_between,
    evaluate_comparability,
)
from app.engines.warehouse import warehouse
from app.models.identity import AuditLog


def _login(client, username: str, password: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert res.status_code == 200, f"Login failed for {username}: {res.text}"
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_independent_python_parity_individual_office_deputy(client, admin_headers):
    """Compares API KPI numbers directly against independent raw DuckDB + pure-Python math."""
    fo = client.post("/api/v1/performance-evaluation/filter-options", json={}, headers=admin_headers)
    assert fo.status_code == 200
    datasets = fo.json()["available_datasets"]
    perf_ds = next(d for d in datasets if d["warehouse_table"] == "wh_perf_eval_events")
    ds_id = perf_ds["id"]

    raw_rows = warehouse.execute_query("SELECT * FROM wh_perf_eval_events", limit=5000)["rows"]
    assert len(raw_rows) >= 300

    # Case-level status parity across entire dataset (matching process_contract 3-way classifier)
    case_statuses: dict[str, set[str]] = {}
    for r in raw_rows:
        ck = f"{r['process_name']}||{r['request_code']}"
        case_statuses.setdefault(ck, set()).add(str(r["status"] or ""))
    finished_cases_global = {
        ck for ck, sts in case_statuses.items()
        if "درگردش" not in sts and "خاتمه یافته" in sts
    }

    # 1. Individual parity for علی رضایی
    target_person = "علی رضایی"
    p_rows = [r for r in raw_rows if r["assignee_name"] == target_person]
    p_uniq = {f"{r['process_name']}||{r['request_code']}" for r in p_rows}
    p_fin = {ck for ck in p_uniq if ck in finished_cases_global}
    p_waits = [float(r["wait_hours"]) for r in p_rows if r["wait_hours"] is not None]
    p_sla_eval = [r for r in p_rows if r["wait_hours"] is not None and r["sla_hours"] is not None]
    p_sla_ok = [r for r in p_sla_eval if float(r["wait_hours"]) <= float(r["sla_hours"])]

    # Step-repeat rework matches SQL ROW_NUMBER() OVER (PARTITION BY process_name, request_code, step_name ORDER BY entered_at, event_id) > 1
    seen_steps: dict[tuple[str, str, str], int] = {}
    rework_event_ids: set[str] = set()
    sorted_raw = sorted(raw_rows, key=lambda r: (str(r["entered_at"] or ""), str(r["event_id"] or "")))
    for r in sorted_raw:
        k = (str(r["process_name"]), str(r["request_code"]), str(r["step_name"]))
        seen_steps[k] = seen_steps.get(k, 0) + 1
        if seen_steps[k] > 1:
            rework_event_ids.add(str(r["event_id"]))
    p_rework = [r for r in p_rows if str(r["event_id"]) in rework_event_ids]

    ind = client.post(
        "/api/v1/performance-evaluation/individual",
        json={"dataset_id": ds_id, "person": target_person},
        headers=admin_headers,
    )
    assert ind.status_code == 200, ind.text
    ik = ind.json()["kpis"]

    assert ik["total_activities"] == len(p_rows)
    assert ik["unique_cases"] == len(p_uniq)
    assert ik["finished_cases"] == len(p_fin)
    assert ik["avg_wait_hours"] == pytest.approx(round(sum(p_waits) / len(p_waits), 2), abs=0.05)
    assert ik["median_wait_hours"] == pytest.approx(round(statistics.median(p_waits), 2), abs=0.05)
    assert ik["sla_compliance_pct"] == pytest.approx(round(len(p_sla_ok) * 100.0 / len(p_sla_eval), 1), abs=0.2)
    assert ik["rework_rate_pct"] == pytest.approx(round(len(p_rework) * 100.0 / len(p_rows), 1), abs=0.2)

    # 2. Office parity for دفتر فناوری اطلاعات
    target_office = "دفتر فناوری اطلاعات"
    o_rows = [r for r in raw_rows if r["office_name"] == target_office]
    o_staff_counts = {}
    for r in o_rows:
        o_staff_counts[r["assignee_name"]] = o_staff_counts.get(r["assignee_name"], 0) + 1
    gini_res = compute_gini_and_imbalance(list(o_staff_counts.values()))

    off = client.post(
        "/api/v1/performance-evaluation/office",
        json={"dataset_id": ds_id, "office": target_office},
        headers=admin_headers,
    )
    assert off.status_code == 200, off.text
    ok = off.json()["kpis"]
    assert ok["total_activities"] == len(o_rows)
    assert ok["active_staff"] == len(o_staff_counts)
    assert ok["workload_gini"] == pytest.approx(gini_res["gini"], abs=0.005)
    assert ok["workload_imbalance_ratio"] == pytest.approx(gini_res["max_to_median_ratio"], abs=0.05)

    # 3. Deputy parity & delay share sums to ~100%
    dep = client.post(
        "/api/v1/performance-evaluation/deputy",
        json={"dataset_id": ds_id, "deputy": "معاونت فنی و زیرساخت"},
        headers=admin_headers,
    )
    assert dep.status_code == 200, dep.text
    d_data = dep.json()
    delay_sum = sum(o["delay_share_pct"] for o in d_data["offices_table"])
    assert delay_sum == pytest.approx(100.0, abs=0.5)


def test_time_basis_modes_tehran_boundary_and_missing_exited_at(client, admin_headers):
    """Tests 4-mode time_basis, Tehran midnight Jalali date conversion, and missing exited_at error."""
    fo = client.post("/api/v1/performance-evaluation/filter-options", json={}, headers=admin_headers).json()
    perf_ds = next(d for d in fo["available_datasets"] if d["warehouse_table"] == "wh_perf_eval_events")
    bpmn_ds = next(d for d in fo["available_datasets"] if d["warehouse_table"] == "wh_process_bpmn_events")

    # On wh_perf_eval_events, exited_at is present and filters cleanly
    r_ent = client.post(
        "/api/v1/performance-evaluation/office",
        json={"dataset_id": perf_ds["id"], "time_basis": "entered_at", "date_from": "1405/05/01", "date_to": "1405/05/31"},
        headers=admin_headers,
    )
    r_ext = client.post(
        "/api/v1/performance-evaluation/office",
        json={"dataset_id": perf_ds["id"], "time_basis": "exited_at", "date_from": "1405/05/01", "date_to": "1405/05/31"},
        headers=admin_headers,
    )
    r_closed = client.post(
        "/api/v1/performance-evaluation/office",
        json={"dataset_id": perf_ds["id"], "time_basis": "case_closed_at", "date_from": "1405/05/01", "date_to": "1405/05/31"},
        headers=admin_headers,
    )
    assert r_ent.status_code == 200
    assert r_ext.status_code == 200
    assert r_closed.status_code == 200

    # On wh_process_bpmn_events (no exited_at column), choosing exited_at must fail clearly with 400 (no silent fallback)
    r_missing = client.post(
        "/api/v1/performance-evaluation/office",
        json={"dataset_id": bpmn_ds["id"], "time_basis": "exited_at"},
        headers=admin_headers,
    )
    assert r_missing.status_code == 400

    # Tehran midnight boundary in DuckDB lookup check
    from zoneinfo import ZoneInfo
    from app.engines.perf_eval_helpers import build_jalali_lookup_rows

    utc_dt = datetime(2026, 3, 20, 22, 0, 0, tzinfo=timezone.utc)
    tehran_date = utc_dt.astimezone(ZoneInfo("Asia/Tehran")).date()
    lookup = build_jalali_lookup_rows([tehran_date])
    assert lookup[0][1] == "1405/01"
    assert lookup[0][2] == "1405/01/01"


def test_working_calendar_shift_and_holiday_exclusion():
    """Tests Iran Sat-Wed 08:00-16:00 working hours & Nowruz holiday exclusion."""
    # Thu 2026-03-19 08:00 UTC (Thu + Fri weekend + Sat 2026-03-21 Nowruz holiday + Sun 2026-03-22 Nowruz holiday) -> Mon 2026-03-23 12:30 UTC (16:00 Tehran)
    # 2026-03-23 08:00 Tehran is 04:30 UTC; 16:00 Tehran is 12:30 UTC -> 1 shift day = 8.0 working hours vs ~100 calendar hours!
    start = datetime(2026, 3, 19, 8, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 3, 23, 12, 30, 0, tzinfo=timezone.utc)
    cal = {
        "timezone": "Asia/Tehran",
        "work_days": [5, 6, 0, 1, 2],  # Sat..Wed
        "shift_start_hour": 8.0,
        "shift_end_hour": 16.0,
        "holidays": ["2026-03-21", "2026-03-22", "2026-03-23"],
    }
    # If 23rd is also a holiday, 0 working hours!
    assert compute_working_hours_between(start, end, cal) == 0.0
    # If 23rd is a normal working Monday, exactly 8.0 working hours!
    cal["holidays"] = ["2026-03-21", "2026-03-22"]
    assert compute_working_hours_between(start, end, cal) == pytest.approx(8.0, abs=0.05)


def test_rbac_idor_cache_isolation_and_no_store_headers(client, admin_headers):
    """Negative security suite: RBAC, IDOR cross-office/cross-person, raw access, cache-control."""
    staff_h = _login(client, "staff_user", "Staff!2026")
    office_h = _login(client, "office_mgr", "Office!2026")
    deputy_h = _login(client, "deputy_mgr", "Deputy!2026")
    viewer_h = _login(client, "viewer", "Viewer!2026")

    # 1. staff_user can view ONLY self (علی رضایی), never another person or office/deputy/executive/raw/settings
    r_self = client.post("/api/v1/performance-evaluation/individual", json={}, headers=staff_h)
    assert r_self.status_code == 200
    assert r_self.json()["entity"]["person"] == "علی رضایی"
    assert "no-store" in r_self.headers.get("cache-control", "").lower()

    assert client.post("/api/v1/performance-evaluation/individual", json={"person": "مریم محمدی"}, headers=staff_h).status_code == 403
    assert client.post("/api/v1/performance-evaluation/individual", json={"assignees": ["مریم محمدی"]}, headers=staff_h).status_code == 403
    assert client.post("/api/v1/performance-evaluation/office", json={}, headers=staff_h).status_code == 403
    assert client.post("/api/v1/performance-evaluation/deputy", json={}, headers=staff_h).status_code == 403
    assert client.put("/api/v1/performance-evaluation/settings", json={"changelog": "hack"}, headers=staff_h).status_code == 403

    # staff_user executive-report & drill-records must stay strictly isolated to self (never leak peer rows)
    r_staff_exec = client.post("/api/v1/performance-evaluation/executive-report", json={}, headers=staff_h)
    assert r_staff_exec.status_code == 200
    assert r_staff_exec.json()["overall_summary"]["total_activities"] == r_self.json()["kpis"]["total_activities"]

    r_staff_drill = client.post("/api/v1/performance-evaluation/drill-records", json={"page": 1, "page_size": 50}, headers=staff_h)
    assert r_staff_drill.status_code == 200
    assert all(item["assignee_name"] == "علی رضایی" for item in r_staff_drill.json()["items"])

    # 2. office_mgr can view دفتر فناوری اطلاعات, must get 403 for any other office or deputy
    r_off_ok = client.post("/api/v1/performance-evaluation/office", json={}, headers=office_h)
    assert r_off_ok.status_code == 200
    assert r_off_ok.json()["entity"]["office_name"] == "دفتر فناوری اطلاعات"
    assert client.post("/api/v1/performance-evaluation/office", json={"office": "دفتر بودجه و مالی"}, headers=office_h).status_code == 403
    assert client.post("/api/v1/performance-evaluation/deputy", json={}, headers=office_h).status_code == 403

    # 3. deputy_mgr can view معاونت فنی و زیرساخت, must get 403 for any other deputy
    r_dep_ok = client.post("/api/v1/performance-evaluation/deputy", json={}, headers=deputy_h)
    assert r_dep_ok.status_code == 200
    assert r_dep_ok.json()["entity"]["deputy_name"] == "معاونت فنی و زیرساخت"
    assert client.post("/api/v1/performance-evaluation/deputy", json={"deputy": "معاونت مالی و پشتیبانی"}, headers=deputy_h).status_code == 403

    # 4. report_viewer must NOT see raw drill records or mutate settings or submit appeals
    assert client.post("/api/v1/performance-evaluation/drill-records", json={}, headers=viewer_h).status_code == 403
    assert client.put("/api/v1/performance-evaluation/settings", json={"changelog": "x"}, headers=viewer_h).status_code == 403
    assert client.post(
        "/api/v1/performance-evaluation/appeals",
        json={"entity_type": "office", "entity_name": "دفتر فناوری اطلاعات", "description": "test"},
        headers=viewer_h,
    ).status_code == 403

    # 5. Cross-user cache isolation: filter-options for office_mgr must list only 1 office whereas admin sees all 6
    fo_off = client.post("/api/v1/performance-evaluation/filter-options", json={}, headers=office_h).json()
    fo_adm = client.post("/api/v1/performance-evaluation/filter-options", json={}, headers=admin_headers).json()
    assert fo_off["options"]["offices"] == ["دفتر فناوری اطلاعات"]
    assert len(fo_adm["options"]["offices"]) == 6


def test_k_anonymity_comparability_and_org_attribution_history(client, admin_headers):
    """Tests k-anonymity suppression, comparability guard, and PerfEvalOrgAssignment re-attribution."""
    # Comparability guard unit check
    comp = evaluate_comparability([
        {"label": "A", "processes": ["P1"], "org_post": "کارشناس اول", "event_count": 5, "sla_coverage_pct": 30.0},
        {"label": "B", "processes": ["P2"], "org_post": "کارشناس دوم", "event_count": 40, "sla_coverage_pct": 90.0},
    ])
    assert comp["status"] == "non_comparable"
    assert len(comp["warnings_fa"]) >= 3

    # k-anonymity test: temporarily raise k_anonymity_min to 20 -> peer benchmark must suppress
    cur_settings = client.get("/api/v1/performance-evaluation/settings", headers=admin_headers).json()
    orig_thr = dict(cur_settings["active_config"]["thresholds"])
    high_k_thr = dict(orig_thr, k_anonymity_min=20)
    upd = client.put(
        "/api/v1/performance-evaluation/settings",
        json={"dataset_id": cur_settings["dataset"]["id"], "thresholds": high_k_thr, "changelog": "Test k=20"},
        headers=admin_headers,
    )
    assert upd.status_code == 200

    try:
        ind = client.post(
            "/api/v1/performance-evaluation/individual",
            json={"dataset_id": cur_settings["dataset"]["id"], "person": "علی رضایی"},
            headers=admin_headers,
        ).json()
        assert ind["charts"]["peer_benchmark"]["k_anonymity_ok"] is False
    finally:
        client.put(
            "/api/v1/performance-evaluation/settings",
            json={"dataset_id": cur_settings["dataset"]["id"], "thresholds": orig_thr, "changelog": "Restore k=3"},
            headers=admin_headers,
        )

    # Historical Org Attribution override test
    oa = client.post(
        "/api/v1/performance-evaluation/org-assignments",
        json={
            "assignee_name": "علی رضایی",
            "office_name": "دفتر انتقالی موقت",
            "deputy_name": "معاونت مالی و پشتیبانی",
            "valid_from": "1405/01/01",
            "valid_to": "1405/02/31",
        },
        headers=admin_headers,
    )
    assert oa.status_code == 200
    oa_id = oa.json()["id"]
    try:
        fo = client.post("/api/v1/performance-evaluation/filter-options", json={}, headers=admin_headers).json()
        assert "دفتر انتقالی موقت" in fo["options"]["offices"]
    finally:
        client.delete(f"/api/v1/performance-evaluation/org-assignments/{oa_id}", headers=admin_headers)


def test_exports_appeals_presets_and_audit_trail(client, admin_headers):
    """Tests Persian PDF & multi-sheet Excel bytes/contents, appeals, presets, and AuditLog."""
    staff_h = _login(client, "staff_user", "Staff!2026")

    # 1. Excel export inspection
    x_res = client.post(
        "/api/v1/performance-evaluation/export",
        json={"section": "individual", "format": "excel", "filters": {"person": "علی رضایی"}},
        headers=admin_headers,
    )
    assert x_res.status_code == 200
    assert x_res.content[:2] == b"PK"
    wb = openpyxl.load_workbook(io.BytesIO(x_res.content))
    assert "شاخص‌های فرد" in wb.sheetnames
    assert "تفکیک گام‌ها" in wb.sheetnames
    ws_steps = wb["تفکیک گام‌ها"]
    assert ws_steps.views.sheetView[0].rightToLeft is True
    assert any(
        isinstance(cell.value, str) and cell.value.startswith("=SUM(")
        for row in ws_steps.iter_rows()
        for cell in row
    )

    # 2. Persian PDF export inspection
    p_res = client.post(
        "/api/v1/performance-evaluation/export",
        json={"section": "executive", "format": "pdf"},
        headers=admin_headers,
    )
    assert p_res.status_code == 200
    assert p_res.content[:5] == b"%PDF-"
    assert len(p_res.content) > 20000

    # 3. Saved personal preset CRUD
    pr = client.post(
        "/api/v1/performance-evaluation/presets",
        json={"page_key": "individual", "name": "نمای تستی علی", "config_json": {"filters": {"time_basis": "entered_at"}}},
        headers=staff_h,
    )
    assert pr.status_code == 200
    pr_id = pr.json()["id"]
    pr_list = client.get("/api/v1/performance-evaluation/presets?page_key=individual", headers=staff_h).json()
    assert any(x["id"] == pr_id for x in pr_list)
    assert client.delete(f"/api/v1/performance-evaluation/presets/{pr_id}", headers=staff_h).status_code == 200

    # 4. Human appeal workflow + AuditLog check
    ap = client.post(
        "/api/v1/performance-evaluation/appeals",
        json={
            "entity_type": "individual",
            "entity_name": "علی رضایی",
            "reason_category": "external_dependency",
            "description": "پرونده منتظر پاسخ واحد استعلام بیرونی بوده است.",
        },
        headers=staff_h,
    )
    assert ap.status_code == 200
    ap_id = ap.json()["id"]
    # staff cannot review own appeal -> 403
    assert client.patch(
        f"/api/v1/performance-evaluation/appeals/{ap_id}",
        json={"status": "approved_adjusted_note", "review_note": "self"},
        headers=staff_h,
    ).status_code == 403
    # admin reviews appeal -> 200
    rev = client.patch(
        f"/api/v1/performance-evaluation/appeals/{ap_id}",
        json={"status": "approved_adjusted_note", "review_note": "تایید شد و در پرونده توضیح درج گردید."},
        headers=admin_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "approved_adjusted_note"

    # 5. Drill & AuditLog check
    dr = client.post(
        "/api/v1/performance-evaluation/drill-records",
        json={"filters": {"person": "علی رضایی"}, "page": 1, "page_size": 10},
        headers=admin_headers,
    )
    assert dr.status_code == 200
    assert dr.json()["total"] > 0

    with SessionLocal() as db:
        actions = {
            row.action
            for row in db.query(AuditLog).filter(AuditLog.action.like("perf_eval_%")).all()
        }
    assert "perf_eval_exported" in actions
    assert "perf_eval_drill_raw" in actions
    assert "perf_eval_appeal_created" in actions
    assert "perf_eval_appeal_reviewed" in actions
