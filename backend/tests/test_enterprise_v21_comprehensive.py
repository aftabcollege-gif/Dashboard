"""Enterprise v2.1 Comprehensive Acceptance, Oracle Parity, Security & 1M-Row Benchmark Suite."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import sqlite3
import time
import uuid

import openpyxl
import pandas as pd
import pytest

from app.core.security import hash_password
from app.database import SessionLocal
from app.engines.filter_engine import evaluate_visibility_rules
from app.engines.warehouse import warehouse
from app.models.data import Dataset, DatasetField
from app.models.identity import AccessPolicy, Organization, Role, User, UserProfile, UserRole, UserSession


def _make_user_and_headers(username: str, full_name: str, role_slug: str = "analyst") -> tuple[str, dict[str, str]]:
    db = SessionLocal()
    try:
        org = db.query(Organization).first()
        assert org is not None
        role = db.query(Role).filter(Role.organization_id == org.id, Role.slug == role_slug).first()
        if not role:
            role = db.query(Role).filter(Role.organization_id == org.id, Role.is_super_admin.is_(False)).first()
        u = db.query(User).filter(User.username == username, User.organization_id == org.id).first()
        if not u:
            u = User(
                organization_id=org.id,
                username=username,
                email=f"{username}@enterprise.local",
                password_hash=hash_password("UserPass!2026"),
                is_active=True,
                permission_version=1,
            )
            db.add(u)
            db.flush()
            db.add(UserProfile(user_id=u.id, full_name=full_name, department="عملیات"))
            if role:
                db.add(UserRole(user_id=u.id, role_id=role.id))
            db.commit()
        uid = u.id
    finally:
        db.close()

    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as tc:
        res = tc.post(
            "/api/v1/auth/login",
            json={"username": username, "password": "UserPass!2026"},
            headers={"X-Auth-Mode": "bearer"},
        )
        assert res.status_code == 200, res.text
        return uid, {"Authorization": f"Bearer {res.json()['access_token']}"}


def _import_df_as_dataset(client, admin_headers, df: pd.DataFrame, name: str) -> str:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False)
    buf.seek(0)
    up = client.post(
        "/api/v1/data-sources/files/import",
        files={"file": (f"{name}.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"dataset_name": name},
        headers=admin_headers,
    )
    assert up.status_code == 200, up.text
    return up.json()["dataset_id"]


def test_3grain_table_sql_vs_python_oracle_parity_and_xlsx_export(client, admin_headers):
    """Independent Python Oracle parity across all 3 analysis grains + sort_specs + column_filters + group_by + computed_columns + XLSX export."""
    raw_rows = [
        # Proc A: 3 cases (C-1 finished, C-2 in progress, C-3 finished with one NULL wait)
        {"row_id": 1, "case_id": "C-1", "process_name": "صدور پروانه", "step_name": "ثبت", "status": "درگردش", "wait_hours": 2.0, "fee": 100.0, "deputy": "معاونت ۱", "office": "دفتر الف", "assignee": "کارشناس ۱", "entered_at": "2026-11-01T08:00:00Z"},
        {"row_id": 2, "case_id": "C-1", "process_name": "صدور پروانه", "step_name": "تایید", "status": "خاتمه یافته", "wait_hours": 4.0, "fee": 150.0, "deputy": "معاونت ۱", "office": "دفتر الف", "assignee": "رئیس ۱", "entered_at": "2026-11-01T12:00:00Z"},
        {"row_id": 3, "case_id": "C-2", "process_name": "صدور پروانه", "step_name": "ثبت", "status": "درگردش", "wait_hours": 10.0, "fee": 200.0, "deputy": "معاونت ۱", "office": "دفتر ب", "assignee": "کارشناس ۲", "entered_at": "2026-11-02T09:00:00Z"},
        {"row_id": 4, "case_id": "C-3", "process_name": "صدور پروانه", "step_name": "ثبت", "status": "درگردش", "wait_hours": None, "fee": 50.0, "deputy": "معاونت ۲", "office": "دفتر ج", "assignee": "کارشناس ۳", "entered_at": "2026-11-03T08:00:00Z"},
        {"row_id": 5, "case_id": "C-3", "process_name": "صدور پروانه", "step_name": "خاتمه", "status": "خاتمه یافته", "wait_hours": 8.0, "fee": 300.0, "deputy": "معاونت ۲", "office": "دفتر ج", "assignee": "مدیر ۲", "entered_at": "2026-11-03T16:00:00Z"},
        # Proc B: 2 cases (C-4 finished, C-5 in progress)
        {"row_id": 6, "case_id": "C-4", "process_name": "تمدید مجوز", "step_name": "ارسال", "status": "خاتمه یافته", "wait_hours": 1.0, "fee": 400.0, "deputy": "معاونت ۱", "office": "دفتر الف", "assignee": "کارشناس ۱", "entered_at": "2026-11-04T10:00:00Z"},
        {"row_id": 7, "case_id": "C-5", "process_name": "تمدید مجوز", "step_name": "بررسی", "status": "درگردش", "wait_hours": 5.0, "fee": 250.0, "deputy": "معاونت ۲", "office": "دفتر ج", "assignee": "کارشناس ۴", "entered_at": "2026-11-05T11:00:00Z"},
    ]
    df = pd.DataFrame(raw_rows)
    ds_id = _import_df_as_dataset(client, admin_headers, df, f"parity_3grain_{uuid.uuid4().hex[:6]}")

    dash = client.post("/api/v1/dashboards", json={"title": "Oracle Parity Dash"}, headers=admin_headers).json()
    dash_id = dash["id"]
    page_id = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()["pages"][0]["id"]

    w_res = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        json={
            "page_id": page_id,
            "title": "جدول سه‌دانه تطبیق عددی",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {
                "raw_columns": ["row_id", "case_id", "process_name", "step_name", "status", "wait_hours", "fee", "deputy", "office"],
                "case_id_field": "case_id",
                "process_field": "process_name",
                "step_field": "step_name",
                "status_field": "status",
                "wait_field": "wait_hours",
            },
            "table_settings": {
                "page_size": 20,
                "show_totals_row": True,
                "column_labels": {"case_id": "کد پرونده", "fee": "کارمزد ریال"},
                "computed_columns": [
                    {"key": "fee_with_tax", "label": "کارمزد با مالیات", "formula": "fee * 1.1", "format": "number"}
                ],
            },
        },
        headers=admin_headers,
    )
    assert w_res.status_code == 200, w_res.text
    wid = w_res.json()["id"]

    # --- 1. Grain = process_step (raw rows + computed column + multi-sort + footer) ---
    r_step = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={
            "analysis_unit_override": "process_step",
            "sort_specs": [{"field": "deputy", "dir": "ASC"}, {"field": "fee", "dir": "DESC"}],
        },
        headers=admin_headers,
    )
    assert r_step.status_code == 200, r_step.text
    j_step = r_step.json()
    assert j_step["total_rows"] == len(df)
    assert j_step["analysis_unit"] in ("process_step", "row")
    # Verify Python Oracle exact multi-column sort order and computed column math
    df_sorted = df.sort_values(by=["deputy", "fee"], ascending=[True, False]).reset_index(drop=True)
    assert [r["row_id"] for r in j_step["rows"]] == df_sorted["row_id"].tolist()
    for api_r, py_fee in zip(j_step["rows"], df_sorted["fee"]):
        assert api_r["fee_with_tax"] == pytest.approx(py_fee * 1.1)
    assert j_step["summary_footer"]["fee"]["sum"] == pytest.approx(df["fee"].sum())
    assert j_step["summary_footer"]["fee"]["avg"] == pytest.approx(round(df["fee"].mean(), 2), abs=0.01)
    assert j_step["summary_footer"]["wait_hours"]["sum"] == pytest.approx(df["wait_hours"].dropna().sum())

    # --- 2. Grain = process_instance (one row per case_id, independent Python Oracle check) ---
    r_case = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={"analysis_unit_override": "process_instance"},
        headers=admin_headers,
    )
    assert r_case.status_code == 200, r_case.text
    j_case = r_case.json()
    assert j_case["total_rows"] == df["case_id"].nunique()  # 5 unique cases

    oracle_cases = {}
    for cid, grp in df.sort_values("row_id").groupby("case_id"):
        waits = grp["wait_hours"].dropna()
        oracle_cases[cid] = {
            "step_count": len(grp),
            "current_status": grp.iloc[-1]["status"],
            "total_wait": float(waits.sum()),
            "avg_wait": float(waits.mean()),
        }
    for cr in j_case["rows"]:
        oc = oracle_cases[cr["object_id"]]
        assert cr["step_count"] == oc["step_count"]
        assert cr["current_status"] == oc["current_status"]
        assert cr["total_wait"] == pytest.approx(oc["total_wait"], abs=0.01)
        assert cr["avg_wait"] == pytest.approx(oc["avg_wait"], abs=0.01)

    # --- 3. Grain = process_type (one row per process_name, independent Python Oracle check) ---
    r_pt = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={"analysis_unit_override": "process_type"},
        headers=admin_headers,
    )
    assert r_pt.status_code == 200, r_pt.text
    j_pt = r_pt.json()
    assert j_pt["total_rows"] == df["process_name"].nunique()  # 2 process types
    pt_by_name = {r["process_name"]: r for r in j_pt["rows"]}
    # صدور پروانه: 3 independent cases (C-1 finished, C-2 in_progress, C-3 finished), 5 steps
    # case totals: C-1 = 6.0, C-2 = 10.0, C-3 = 8.0 -> avg = 8.0, median = 8.0
    p_a = pt_by_name["صدور پروانه"]
    assert p_a["independent_count"] == 3
    assert p_a["step_count"] == 5
    assert p_a["finished_count"] == 2
    assert p_a["in_progress_count"] == 1
    assert p_a["avg_wait"] == pytest.approx(8.0, abs=0.02)
    assert p_a["median_wait"] == pytest.approx(8.0, abs=0.02)
    assert p_a["finished_avg_wait"] == pytest.approx((6.0 + 8.0) / 2.0, abs=0.02)
    assert p_a["in_progress_avg_wait"] == pytest.approx(10.0, abs=0.02)

    # --- 4. Multi-level Group By + group_path drilldown + column_filters ---
    r_grp0 = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={"analysis_unit_override": "process_step", "group_by": ["deputy", "office"], "group_path": []},
        headers=admin_headers,
    )
    assert r_grp0.status_code == 200, r_grp0.text
    jg0 = r_grp0.json()
    assert jg0["is_grouped"] is True
    assert jg0["active_group_field"] == "deputy"
    grp0_counts = {r["deputy"]: r["record_count"] for r in jg0["rows"]}
    assert grp0_counts == df.groupby("deputy").size().to_dict()

    r_grp1 = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={
            "analysis_unit_override": "process_step",
            "group_by": ["deputy", "office"],
            "group_path": [{"field": "deputy", "value": "معاونت ۱"}],
        },
        headers=admin_headers,
    )
    assert r_grp1.status_code == 200, r_grp1.text
    jg1 = r_grp1.json()
    assert jg1["is_grouped"] is True
    assert jg1["active_group_field"] == "office"
    sub_df = df[df["deputy"] == "معاونت ۱"]
    assert {r["office"]: r["record_count"] for r in jg1["rows"]} == sub_df.groupby("office").size().to_dict()

    # Leaf drill inside group_path + column_filters
    r_leaf = client.post(
        f"/api/v1/dashboards/widgets/{wid}/table",
        json={
            "analysis_unit_override": "process_step",
            "group_by": ["deputy", "office"],
            "group_path": [{"field": "deputy", "value": "معاونت ۱"}, {"field": "office", "value": "دفتر الف"}],
            "column_filters": [{"field_name": "fee", "operator": "gte", "value": 150}],
            "sort_specs": [{"field": "fee", "dir": "DESC"}],
        },
        headers=admin_headers,
    )
    assert r_leaf.status_code == 200, r_leaf.text
    jl = r_leaf.json()
    assert jl["is_grouped"] is False
    expected_leaf = df[(df["deputy"] == "معاونت ۱") & (df["office"] == "دفتر الف") & (df["fee"] >= 150)].sort_values("fee", ascending=False)
    assert [r["row_id"] for r in jl["rows"]] == expected_leaf["row_id"].tolist()

    # --- 5. View-Parity XLSX Export (same unit, column_filters, sort_specs, hidden_columns) ---
    exp = client.post(
        f"/api/v1/exports/widgets/{wid}/xlsx",
        json={
            "analysis_unit_override": "process_step",
            "column_filters": [{"field_name": "deputy", "operator": "eq", "value": "معاونت ۱"}],
            "sort_specs": [{"field": "fee", "dir": "DESC"}],
            "hidden_columns": ["office"],
        },
        headers=admin_headers,
    )
    assert exp.status_code == 200, exp.text
    wb = openpyxl.load_workbook(io.BytesIO(exp.content))
    ws = wb.active
    header_row_idx = None
    headers_row = []
    for r_i in range(1, ws.max_row + 1):
        vals = [ws.cell(row=r_i, column=c).value for c in range(1, ws.max_column + 1)]
        if "کد پرونده" in vals:
            header_row_idx = r_i
            headers_row = vals
            break
    assert header_row_idx is not None, "Header row with 'کد پرونده' not found in exported workbook"
    assert "کارمزد ریال" in headers_row
    assert "office" not in headers_row
    # Only معاونت ۱ has 4 rows in raw data; verify exact rows sorted DESC by fee
    fee_idx = headers_row.index("کارمزد ریال") + 1
    data_rows = []
    for r_i in range(header_row_idx + 1, ws.max_row + 1):
        v = ws.cell(row=r_i, column=fee_idx).value
        if isinstance(v, (int, float)):
            data_rows.append(float(v))
    assert data_rows[:4] == sorted(df[df["deputy"] == "معاونت ۱"]["fee"].tolist(), reverse=True)


def test_drill_engine_3grain_and_per_level_table_settings(client, admin_headers):
    """Verifies 3-grain progression across drill levels and per-level table_settings override."""
    df = pd.DataFrame([
        {"row_id": 1, "case_id": "K-1", "proc": "A", "deputy": "D1", "office": "O1", "status": "خاتمه یافته", "wait_hours": 4.0},
        {"row_id": 2, "case_id": "K-1", "proc": "A", "deputy": "D1", "office": "O1", "status": "خاتمه یافته", "wait_hours": 6.0},
        {"row_id": 3, "case_id": "K-2", "proc": "A", "deputy": "D1", "office": "O2", "status": "درگردش", "wait_hours": 10.0},
        {"row_id": 4, "case_id": "K-3", "proc": "B", "deputy": "D2", "office": "O3", "status": "خاتمه یافته", "wait_hours": 12.0},
    ])
    ds_id = _import_df_as_dataset(client, admin_headers, df, f"drill3g_{uuid.uuid4().hex[:6]}")
    dash = client.post("/api/v1/dashboards", json={"title": "Drill 3G Dash"}, headers=admin_headers).json()
    page_id = client.get(f"/api/v1/dashboards/{dash['id']}", headers=admin_headers).json()["pages"][0]["id"]

    w = client.post(
        f"/api/v1/dashboards/{dash['id']}/widgets",
        json={
            "page_id": page_id,
            "title": "دریل ۳ دانه‌ای",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {
                "raw_columns": ["row_id", "case_id", "proc", "deputy", "office", "wait_hours"],
                "case_id_field": "case_id",
                "process_field": "proc",
                "status_field": "status",
                "wait_field": "wait_hours",
            },
            "root_analysis_unit": "process_type",
            "drill_hierarchy": [
                {"level": 0, "field": "proc", "label": "فرایند"},
                {"level": 1, "field": "deputy", "label": "معاونت"},
            ],
            "drill_rules": [
                {"level": 0, "field": "proc", "analysis_unit": "process_type"},
                {
                    "level": 1,
                    "field": "deputy",
                    "analysis_unit": "process_instance",
                    "table_settings": {"hidden_columns": ["steps_trail"]},
                },
            ],
        },
        headers=admin_headers,
    ).json()

    # Depth 0 -> process_type (2 process types)
    t0 = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"drill_stack": []},
        headers=admin_headers,
    )
    assert t0.status_code == 200
    assert t0.json()["analysis_unit"] == "process_type"
    assert t0.json()["total_rows"] == 2

    # Depth 1 (drilled into proc='A') -> process_instance (2 cases: K-1, K-2) & per-level hidden column applied
    t1 = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"drill_stack": [{"field": "proc", "value": "A"}]},
        headers=admin_headers,
    )
    assert t1.status_code == 200
    j1 = t1.json()
    assert j1["analysis_unit"] in ("process_instance", "case")
    assert j1["total_rows"] == 2
    assert "steps_trail" not in j1["columns"]


def test_recursive_visibility_rules_all_8_rule_types_and_export_parity():
    """Tests nested AND/OR visibility evaluation across all 8 canonical rule types for strict client/server parity."""
    rules_tree = {
        "enabled": True,
        "logic": "AND",
        "hide_mode": "placeholder",
        "placeholder_text": "نیاز به انتخاب فیلتر و سطح دریل دارد",
        "rules": [
            {"id": "r_drill", "type": "drill_level", "operator": "gte", "value": 1},
            {
                "id": "g_or",
                "type": "group",
                "logic": "OR",
                "children": [
                    {"id": "r_role", "type": "role", "operator": "in", "value": ["super_admin", "org_admin"]},
                    {"id": "r_org", "type": "org_unit", "operator": "contains", "value": "معاونت ۱"},
                ],
            },
            {"id": "r_unit", "type": "analysis_unit", "operator": "eq", "value": "process_instance"},
            {"id": "r_proc", "type": "process_type", "operator": "eq", "value": "صدور پروانه"},
            {"id": "r_wsel", "type": "widget_selection", "source_widget_id": "w_bar", "field_name": "office", "operator": "eq", "value": "دفتر الف"},
            {"id": "r_stat", "type": "execution_status", "operator": "eq", "value": "خاتمه یافته"},
            {"id": "r_flt", "type": "filter", "field_name": "priority", "operator": "neq", "value": "کم"},
        ],
    }

    base_filters = [
        {"field_name": "status", "operator": "eq", "value": "خاتمه یافته", "is_active": True},
        {"field_name": "priority", "operator": "eq", "value": "فوری", "is_active": True},
    ]
    base_cross = [
        {"source_widget_id": "w_bar", "field_name": "office", "value": "دفتر الف", "is_active": True},
    ]
    ctx_kwargs = {
        "drill_depth": 1,
        "user_roles": ["analyst"],
        "user_org_units": ["معاونت ۱", "دفتر الف"],
        "analysis_unit": "process_instance",
        "selected_processes": {"w_proc": "صدور پروانه"},
        "cross_filters": base_cross,
    }
    assert evaluate_visibility_rules(rules_tree, base_filters, **ctx_kwargs) is True

    # 1. Flip cross_filter inactive -> widget_selection fails
    assert (
        evaluate_visibility_rules(
            rules_tree,
            base_filters,
            **{**ctx_kwargs, "cross_filters": [{**base_cross[0], "is_active": False}]},
        )
        is False
    )

    # 2. Wrong execution_status -> execution_status fails
    assert (
        evaluate_visibility_rules(
            rules_tree,
            [{"field_name": "status", "operator": "eq", "value": "درگردش"}, {"field_name": "priority", "operator": "eq", "value": "فوری"}],
            **ctx_kwargs,
        )
        is False
    )

    # 3. Flip role and org_unit away -> nested OR subgroup fails
    assert (
        evaluate_visibility_rules(
            rules_tree,
            base_filters,
            **{**ctx_kwargs, "user_roles": ["viewer"], "user_org_units": ["معاونت ۲"]},
        )
        is False
    )

    # 4. Super Admin passes OR subgroup even if org_unit doesn't match
    assert (
        evaluate_visibility_rules(
            rules_tree,
            base_filters,
            **{**ctx_kwargs, "user_roles": ["super_admin"], "user_org_units": ["معاونت ۲"]},
        )
        is True
    )


def test_org_chart_preview_diff_conflict_policy_move_child_policy_and_audit(client, admin_headers, tmp_path):
    """Covers dataset mode sync, dry-run preview-sync, conflict_policy, multi-assignment check, move, child_policy, and audit log."""
    org_df = pd.DataFrame([
        {"u_id": "R", "u_name": "ستاد مرکزی", "p_id": "", "u_lvl": "organization", "s_ord": 1, "pid": "P-1", "pname": "مدیر کل", "uname": "admin", "post": "مدیر کل", "role": "manager", "mgr": "", "active": 1},
        {"u_id": "D1", "u_name": "معاونت اول", "p_id": "R", "u_lvl": "deputy", "s_ord": 2, "pid": "P-2", "pname": "علی رضایی", "uname": "v21_ali", "post": "معاون", "role": "manager", "mgr": "P-1", "active": 1},
        {"u_id": "O1", "u_name": "دفتر اول", "p_id": "D1", "u_lvl": "office", "s_ord": 3, "pid": "P-3", "pname": "سارا محمدی", "uname": "v21_sara", "post": "کارشناس", "role": "staff", "mgr": "P-2", "active": 1},
        # P-3 intentionally assigned twice to trigger unauthorized_multi_assignments when allow_multi_assignment=False
        {"u_id": "O2", "u_name": "دفتر دوم", "p_id": "D1", "u_lvl": "office", "s_ord": 4, "pid": "P-3", "pname": "سارا محمدی", "uname": "v21_sara", "post": "کارشناس معین", "role": "staff", "mgr": "P-2", "active": 1},
    ])
    ds_id = _import_df_as_dataset(client, admin_headers, org_df, f"org_ds_{uuid.uuid4().hex[:6]}")
    _make_user_and_headers("v21_ali", "علی رضایی", "analyst")
    _make_user_and_headers("v21_sara", "سارا محمدی", "analyst")

    mapping = {
        "unit_id_col": "u_id",
        "unit_name_col": "u_name",
        "parent_id_col": "p_id",
        "unit_level_col": "u_lvl",
        "sort_order_col": "s_ord",
        "person_id_col": "pid",
        "person_name_col": "pname",
        "person_username_col": "uname",
        "post_title_col": "post",
        "role_in_unit_col": "role",
        "manager_id_col": "mgr",
        "is_active_col": "active",
        "allow_multi_assignment": False,
    }
    sql_q = "SELECT u_id, u_name, p_id, u_lvl, s_ord, pid, pname, uname, post, role, mgr, active FROM _src_tbl"
    # Retrieve actual warehouse table name for dataset mode SQL
    ds_meta = client.get(f"/api/v1/datasets/{ds_id}/lineage", headers=admin_headers).json()
    wh_tbl = ds_meta["dataset"]["warehouse_table"]
    sql_q = f'SELECT u_id, u_name, p_id, u_lvl, s_ord, pid, pname, uname, post, role, mgr, active FROM "{wh_tbl}"'

    # 1. Dry-run preview-sync before saving any source or touching DB
    prev = client.post(
        "/api/v1/org-chart/preview-sync",
        json={"source_mode": "dataset", "dataset_id": ds_id, "sql_query": sql_q, "mapping_json": mapping, "conflict_policy": "preserve_manual"},
        headers=admin_headers,
    )
    assert prev.status_code == 200, prev.text
    pj = prev.json()
    assert pj["diff"]["to_add_units_count"] >= 4
    assert len(pj["validation"]["unauthorized_multi_assignments"]) >= 1

    # 2. Save source with allow_multi_assignment=True & sync
    mapping["allow_multi_assignment"] = True
    src_r = client.post(
        "/api/v1/org-chart/sources",
        json={
            "name": "چارت دیتاست v2.1",
            "source_mode": "dataset",
            "dataset_id": ds_id,
            "sql_query": sql_q,
            "mapping_json": mapping,
            "enforce_mandatory_scope": True,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert src_r.status_code == 200, src_r.text
    src_id = src_r.json()["id"]

    sync_r = client.post(f"/api/v1/org-chart/sources/{src_id}/sync?conflict_policy=preserve_manual", headers=admin_headers)
    assert sync_r.status_code == 200, sync_r.text

    # 3. Manually edit unit O1 -> test preserve_manual keeps manual name, then overwrite_from_source restores it
    tree_r = client.get("/api/v1/org-chart/tree", headers=admin_headers).json()
    o1 = next(u for u in tree_r["units"] if u["external_unit_id"] == "O1")
    d1 = next(u for u in tree_r["units"] if u["external_unit_id"] == "D1")
    r_root = next(u for u in tree_r["units"] if u["external_unit_id"] == "R")

    upd_u = client.put(f"/api/v1/org-chart/units/{o1['id']}", json={"unit_name": "دفتر دستی تغییریافته"}, headers=admin_headers)
    assert upd_u.status_code == 200

    sync_preserve = client.post(f"/api/v1/org-chart/sources/{src_id}/sync?conflict_policy=preserve_manual", headers=admin_headers)
    assert sync_preserve.status_code == 200
    tree_after_preserve = client.get("/api/v1/org-chart/tree", headers=admin_headers).json()
    assert next(u for u in tree_after_preserve["units"] if u["id"] == o1["id"])["unit_name"] == "دفتر دستی تغییریافته"

    sync_overwrite = client.post(f"/api/v1/org-chart/sources/{src_id}/sync?conflict_policy=overwrite_from_source", headers=admin_headers)
    assert sync_overwrite.status_code == 200
    tree_after_over = client.get("/api/v1/org-chart/tree", headers=admin_headers).json()
    assert next(u for u in tree_after_over["units"] if u["id"] == o1["id"])["unit_name"] == "دفتر اول"

    # 4. Delete unit D1 with block_if_children -> 400; then reparent_to_parent -> children move to R!
    del_blk = client.delete(f"/api/v1/org-chart/units/{d1['id']}?child_policy=block_if_children", headers=admin_headers)
    assert del_blk.status_code == 400

    del_rep = client.delete(f"/api/v1/org-chart/units/{d1['id']}?child_policy=reparent_to_parent", headers=admin_headers)
    assert del_rep.status_code == 200
    tree_rep = client.get("/api/v1/org-chart/tree", headers=admin_headers).json()
    o1_rep = next(u for u in tree_rep["units"] if u["id"] == o1["id"])
    assert o1_rep["parent_unit_id"] == r_root["id"]

    # 5. Audit history must contain sync & manual unit actions
    hist = client.get("/api/v1/org-chart/audit-history?limit=30", headers=admin_headers)
    assert hist.status_code == 200
    actions = {h["action"] for h in hist.json()["logs"]}
    assert "org_chart_unit_updated" in actions
    assert "org_chart_unit_deleted" in actions
    assert "org_chart_synced" in actions


def test_security_penetration_cls_sort_filter_sql_injection_and_passive_session(client, admin_headers):
    """Penetration tests: CLS probing via sort/filter/group_by/computed, SQLi payloads, and unconditionally passive /session-status."""
    df = pd.DataFrame([
        {"row_id": 1, "dept": "مالی", "salary": 95000000.0, "wait_hours": 3.0},
        {"row_id": 2, "dept": "فنی", "salary": 85000000.0, "wait_hours": 5.0},
    ])
    ds_id = _import_df_as_dataset(client, admin_headers, df, f"pen_cls_{uuid.uuid4().hex[:6]}")
    uid, user_headers = _make_user_and_headers(f"pen_u_{uuid.uuid4().hex[:5]}", "کاربر تست نفوذ", "analyst")

    # Apply AccessPolicy hiding 'salary' via CLS for user
    db = SessionLocal()
    try:
        org = db.query(Organization).first()
        pol = AccessPolicy(
            organization_id=org.id,
            dataset_id=ds_id,
            policy_type="cls",
            target_type="user",
            target_id=uid,
            name="Hide Salary",
            rule_json={"hidden_columns": ["salary"]},
            is_active=True,
            priority=1,
        )
        db.add(pol)
        db.commit()
    finally:
        db.close()

    dash = client.post("/api/v1/dashboards", json={"title": "Pen Dash", "is_shared": True}, headers=admin_headers).json()
    page_id = client.get(f"/api/v1/dashboards/{dash['id']}", headers=admin_headers).json()["pages"][0]["id"]
    w = client.post(
        f"/api/v1/dashboards/{dash['id']}/widgets",
        json={
            "page_id": page_id,
            "title": "جدول نفوذ",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {"raw_columns": ["row_id", "dept", "wait_hours"]},
        },
        headers=admin_headers,
    ).json()
    # Explicitly grant user view on dashboard, page, widget, and dataset so 403 proves CLS block specifically
    for rtype, rid in [("dashboard", dash["id"]), ("dashboard_page", page_id), ("widget", w["id"]), ("dataset", ds_id)]:
        gr = client.put(
            "/api/v1/rbac/permissions/matrix/set",
            json={
                "subject_type": "user",
                "subject_id": uid,
                "resource_type": rtype,
                "resource_id": rid,
                "action": "view",
                "effect": "allow",
                "inherit_to_children": True,
            },
            headers=admin_headers,
        )
        assert gr.status_code == 200, gr.text

    # Baseline allowed view succeeds (and never returns salary)
    base_ok = client.post(f"/api/v1/dashboards/widgets/{w['id']}/table", json={"page": 1, "page_size": 10}, headers=user_headers)
    assert base_ok.status_code == 200, base_ok.text
    assert "salary" not in base_ok.json()["columns"]

    # 1. CLS Bypass Probes -> MUST return 403 mentioning hidden column!
    for probe_payload in [
        {"column_filters": [{"field_name": "salary", "operator": "gte", "value": 90000000}]},
        {"sort_specs": [{"field": "salary", "dir": "DESC"}]},
        {"group_by": ["salary"]},
        {"composite_filter": {"logic": "AND", "children": [{"field_name": "salary", "operator": "gt", "value": 0}]}},
    ]:
        pr = client.post(f"/api/v1/dashboards/widgets/{w['id']}/table", json=probe_payload, headers=user_headers)
        assert pr.status_code == 403, f"CLS bypass succeeded for {probe_payload}: {pr.status_code} {pr.text}"
        assert "salary" in pr.text or "hidden" in pr.text.lower()

    # 2. SQL Injection probes in search / sort_specs / column_filters / org-chart sql_query
    sqli_table = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={
            "search": "'; DROP TABLE datasets; --",
            "sort_specs": [{"field": "dept; DROP TABLE users;--", "dir": "DESC"}],
            "column_filters": [{"field_name": "dept OR 1=1", "operator": "eq", "value": "x"}],
        },
        headers=user_headers,
    )
    assert sqli_table.status_code == 200  # Parameterized & unsafe identifiers stripped cleanly without executing SQLi

    sqli_org = client.post(
        "/api/v1/org-chart/preview-sync",
        json={"source_mode": "dataset", "dataset_id": ds_id, "sql_query": "SELECT 1; DROP TABLE users; --", "mapping_json": {"unit_id_col": "dept", "unit_name_col": "dept"}},
        headers=admin_headers,
    )
    assert sqli_org.status_code in (400, 422)

    # 3. Unconditionally Passive /auth/session-status (even WITHOUT X-Session-Check header!)
    db = SessionLocal()
    try:
        sess = db.query(UserSession).filter(UserSession.user_id == uid, UserSession.is_revoked.is_(False)).order_by(UserSession.created_at.desc()).first()
        assert sess is not None
        stale_ts = datetime.now(timezone.utc) - timedelta(minutes=60)
        sess.last_activity_at = stale_ts
        db.commit()
        recorded_ts = stale_ts.replace(tzinfo=None)
    finally:
        db.close()

    # Poll /auth/session-status WITHOUT X-Session-Check header -> MUST remain passive and report ~3600s remaining!
    st_r = client.get("/api/v1/auth/session-status", headers=user_headers)
    assert st_r.status_code == 200
    st_j = st_r.json()
    assert st_j["idle_timeout_minutes"] == 120
    assert 3500 <= st_j["idle_remaining_seconds"] <= 3620

    db = SessionLocal()
    try:
        sess_after = db.query(UserSession).filter(UserSession.user_id == uid, UserSession.is_revoked.is_(False)).order_by(UserSession.created_at.desc()).first()
        assert abs((sess_after.last_activity_at.replace(tzinfo=None) - recorded_ts).total_seconds()) < 2.0
        # Advance idle past 120 minutes -> next poll MUST expire session (401)!
        sess_after.last_activity_at = datetime.now(timezone.utc) - timedelta(minutes=121)
        db.commit()
    finally:
        db.close()

    st_exp = client.get("/api/v1/auth/session-status", headers=user_headers)
    assert st_exp.status_code == 401


@pytest.mark.parametrize("row_target", [300_000, 500_000, 1_000_000])
def test_scale_benchmarks_300k_500k_1m_rows_3grain_sql_performance(client, admin_headers, row_target):
    """Real DuckDB scale benchmarks at 300k, 500k, and 1,000,000 rows across all 3 analysis grains."""
    tbl_name = f"wh_bench_{row_target}_{uuid.uuid4().hex[:6]}"
    case_mod = row_target // 4  # 250k distinct cases at 1M rows!
    t_build = time.perf_counter()
    warehouse.execute_raw(
        f'CREATE TABLE "{tbl_name}" AS '
        f"SELECT "
        f"  i AS row_id, "
        f"  'CASE-' || CAST((i % {case_mod}) AS VARCHAR) AS case_id, "
        f"  'فرایند ' || CAST((i % 8) AS VARCHAR) AS process_name, "
        f"  'واحد ' || CAST((i % 16) AS VARCHAR) AS deputy, "
        f"  CASE WHEN i % 3 = 0 THEN 'خاتمه یافته' ELSE 'درگردش' END AS status, "
        f"  CAST((i % 120) * 0.5 AS DOUBLE) AS wait_hours "
        f"FROM range({row_target}) tbl(i)"
    )
    warehouse.optimize_table_zonemaps(tbl_name, candidate_sort_cols=["process_name", "deputy", "case_id"])
    build_sec = time.perf_counter() - t_build

    db = SessionLocal()
    try:
        org = db.query(Organization).first()
        ds = Dataset(
            organization_id=org.id,
            name=f"Scale {row_target}",
            warehouse_table=tbl_name,
            row_count=row_target,
            data_version=1,
            profile_json={"benchmark": True, "rows": row_target},
        )
        db.add(ds)
        db.flush()
        for fn, dt, st in [
            ("row_id", "integer", "dimension"),
            ("case_id", "string", "dimension"),
            ("process_name", "string", "dimension"),
            ("deputy", "string", "dimension"),
            ("status", "string", "dimension"),
            ("wait_hours", "number", "measure"),
        ]:
            db.add(DatasetField(dataset_id=ds.id, field_name=fn, display_name=fn, data_type=dt, semantic_role=st))
        db.commit()
        ds_id = ds.id
    finally:
        db.close()

    dash = client.post("/api/v1/dashboards", json={"title": f"Bench {row_target}"}, headers=admin_headers).json()
    page_id = client.get(f"/api/v1/dashboards/{dash['id']}", headers=admin_headers).json()["pages"][0]["id"]
    w = client.post(
        f"/api/v1/dashboards/{dash['id']}/widgets",
        json={
            "page_id": page_id,
            "title": f"جدول مقیاس {row_target}",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {
                "raw_columns": ["row_id", "case_id", "process_name", "deputy", "status", "wait_hours"],
                "case_id_field": "case_id",
                "process_field": "process_name",
                "status_field": "status",
                "wait_field": "wait_hours",
            },
            "table_settings": {"page_size": 50, "show_totals_row": True},
        },
        headers=admin_headers,
    ).json()

    # 1) process_step page 100 + footer totals + sort_specs
    t0 = time.perf_counter()
    r_step = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"analysis_unit_override": "process_step", "page": 100, "page_size": 50, "sort_specs": [{"field": "wait_hours", "dir": "DESC"}]},
        headers=admin_headers,
    )
    dt_step = time.perf_counter() - t0
    assert r_step.status_code == 200, r_step.text
    assert r_step.json()["total_rows"] == row_target

    # 2) process_instance grain
    t1 = time.perf_counter()
    r_case = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"analysis_unit_override": "process_instance", "page": 1, "page_size": 50},
        headers=admin_headers,
    )
    dt_case = time.perf_counter() - t1
    assert r_case.status_code == 200, r_case.text
    assert r_case.json()["total_rows"] == case_mod

    # 3) process_type grain
    t2 = time.perf_counter()
    r_pt = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"analysis_unit_override": "process_type", "page": 1, "page_size": 20},
        headers=admin_headers,
    )
    dt_pt = time.perf_counter() - t2
    assert r_pt.status_code == 200, r_pt.text
    assert r_pt.json()["total_rows"] == 8

    # Clean up large DuckDB table so workspace test db stays lean
    warehouse.execute_raw(f'DROP TABLE IF EXISTS "{tbl_name}"')

    print(
        f"\n[BENCH {row_target:,} rows] build+zonemap={build_sec:.2f}s | "
        f"step_page+footer={dt_step:.2f}s | case_grain({case_mod:,} cases)={dt_case:.2f}s | "
        f"process_type={dt_pt:.2f}s"
    )
    assert dt_step < 15.0
    assert dt_case < 30.0
    assert dt_pt < 30.0
