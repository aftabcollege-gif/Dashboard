"""Comprehensive Enterprise v2.0 verification suite covering all architectural & security upgrades."""

from __future__ import annotations

import io
import sqlite3
import time
import uuid

import pandas as pd
import pytest

from app.core.security import hash_password
from app.database import SessionLocal
from app.engines.warehouse import warehouse
from app.models.data import DataSource, Dataset, DatasetField
from app.models.identity import Organization, Role, User, UserProfile, UserRole
from app.models.intelligence import ProcessDatasetMapping


def _create_scoped_user(username: str, full_name: str, role_slug: str = "analyst") -> tuple[str, dict[str, str]]:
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

    with TestClient(app) as tmp_c:
        lr = tmp_c.post(
            "/api/v1/auth/login",
            json={"username": username, "password": "UserPass!2026"},
            headers={"X-Auth-Mode": "bearer"},
        )
        assert lr.status_code == 200, lr.text
        return uid, {"Authorization": f"Bearer {lr.json()['access_token']}"}


def test_v2_session_policy_120min_admin_override_and_restore(client, admin_headers):
    pol_res = client.get("/api/v1/rbac/session-policy", headers=admin_headers)
    assert pol_res.status_code == 200, pol_res.text
    pol = pol_res.json()
    assert pol["idle_timeout_minutes"] == 120
    assert pol["idle_timeout_seconds"] == 7200
    assert pol["warning_before_seconds"] == 300
    assert pol["allow_session_extend"] is True

    try:
        upd = client.put(
            "/api/v1/rbac/session-policy",
            json={
                "idle_timeout_minutes": 45,
                "warning_before_seconds": 120,
                "allow_session_extend": False,
                "enforce_org_chart_rls": True,
                "reason": "v2 test override",
            },
            headers=admin_headers,
        )
        assert upd.status_code == 200, upd.text

        st = client.get("/api/v1/auth/session-status", headers={**admin_headers, "X-Session-Check": "passive"})
        assert st.status_code == 200
        st_j = st.json()
        assert st_j["idle_timeout_minutes"] == 45
        assert st_j["idle_timeout_seconds"] == 2700
        assert st_j["allow_session_extend"] is False

        ext = client.post("/api/v1/auth/extend", headers=admin_headers)
        assert ext.status_code == 403
    finally:
        # Always restore 120-min default policy
        client.put(
            "/api/v1/rbac/session-policy",
            json={
                "idle_timeout_minutes": 120,
                "warning_before_seconds": 300,
                "allow_session_extend": True,
                "enforce_org_chart_rls": True,
                "reason": "restore default",
            },
            headers=admin_headers,
        )


def test_v2_dynamic_org_chart_sync_cycle_validation_and_hierarchical_rls(client, admin_headers, tmp_path):
    # 1. Create an external SQLite org-chart database (zero hardcode!)
    org_db = tmp_path / "hr_org.sqlite"
    conn = sqlite3.connect(str(org_db))
    conn.execute("CREATE TABLE hr_units (u_id TEXT, u_name TEXT, p_id TEXT, u_lvl TEXT, person TEXT, uname TEXT, role TEXT)")
    conn.executemany(
        "INSERT INTO hr_units VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("U-ROOT", "سازمان مرکزی", "", "organization", "مدیر کل", "admin", "manager"),
            ("U-DEP-IT", "معاونت فناوری اطلاعات", "U-ROOT", "deputy", "معاون فناوری", "v2_deputy_it", "manager"),
            ("U-OFF-DATA", "دفتر داده و هوش تجاری", "U-DEP-IT", "office", "رئیس دفتر داده", "v2_office_data", "manager"),
            ("U-OFF-SEC", "دفتر امنیت سایبری", "U-DEP-IT", "office", "رئیس دفتر امنیت", "v2_office_sec", "manager"),
            ("U-OFF-DATA", "دفتر داده و هوش تجاری", "U-DEP-IT", "office", "کارشناس سارا", "v2_staff_sara", "staff"),
        ],
    )
    conn.commit()
    conn.close()

    # Create users
    uid_dep, h_dep = _create_scoped_user("v2_deputy_it", "معاون فناوری")
    uid_data, h_data = _create_scoped_user("v2_office_data", "رئیس دفتر داده")
    uid_sec, h_sec = _create_scoped_user("v2_office_sec", "رئیس دفتر امنیت")
    uid_sara, h_sara = _create_scoped_user("v2_staff_sara", "کارشناس سارا")
    uid_orphan, h_orphan = _create_scoped_user("v2_orphan_user", "کاربر بدون سمت")

    # Register SQLite DataSource for Org Chart
    ds_conn = client.post(
        "/api/v1/data-sources",
        json={"name": "HR Org SQLite", "source_type": "sqlite", "config_json": {"file_path": str(org_db)}},
        headers=admin_headers,
    )
    assert ds_conn.status_code == 200, ds_conn.text
    hr_ds_id = ds_conn.json()["id"]

    # Preview Query & Auto-Suggested Mapping
    prev = client.post(
        "/api/v1/org-chart/sources/preview-query",
        json={
            "source_mode": "datasource_query",
            "data_source_id": hr_ds_id,
            "sql_query": "SELECT u_id, u_name, p_id, u_lvl, person, uname, role FROM hr_units",
        },
        headers=admin_headers,
    )
    assert prev.status_code == 200, prev.text
    assert "u_id" in prev.json()["columns"]
    assert len(prev.json()["sample_rows"]) == 5

    # Cycle detection validation endpoint
    cyc = client.post(
        "/api/v1/org-chart/validate",
        json={
            "units": [
                {"external_unit_id": "A", "parent_external_id": "B", "unit_name": "A"},
                {"external_unit_id": "B", "parent_external_id": "A", "unit_name": "B"},
            ],
            "assignments": [],
        },
        headers=admin_headers,
    )
    assert cyc.status_code == 200
    assert cyc.json()["is_valid"] is False
    assert len(cyc.json()["cycles"]) >= 1

    # Create OrgChartSource & Sync
    src_r = client.post(
        "/api/v1/org-chart/sources",
        json={
            "name": "چارت رسمی منابع انسانی",
            "source_mode": "datasource_query",
            "data_source_id": hr_ds_id,
            "sql_query": "SELECT u_id, u_name, p_id, u_lvl, person, uname, role FROM hr_units",
            "mapping_json": {
                "unit_id_col": "u_id",
                "unit_name_col": "u_name",
                "parent_id_col": "p_id",
                "unit_level_col": "u_lvl",
                "person_name_col": "person",
                "username_col": "uname",
                "position_role_col": "role",
            },
            "enforce_mandatory_scope": True,
        },
        headers=admin_headers,
    )
    assert src_r.status_code == 200, src_r.text
    src_id = src_r.json()["id"]

    try:
        sync_r = client.post(f"/api/v1/org-chart/sources/{src_id}/sync", headers=admin_headers)
        assert sync_r.status_code == 200, sync_r.text
        sm = sync_r.json()["summary"]
        assert (sm["added_units"] + sm["updated_units"]) == 4
        assert sm["synced_assignments"] >= 4

        tree_r = client.get("/api/v1/org-chart/tree", headers=admin_headers)
        assert tree_r.status_code == 200
        units_by_ext = {u["external_unit_id"]: u for u in tree_r.json()["units"]}
        assert set(["U-ROOT", "U-DEP-IT", "U-OFF-DATA", "U-OFF-SEC"]).issubset(units_by_ext.keys())

        # Verify /org-chart/my-scope per user role
        sc_data = client.get("/api/v1/org-chart/my-scope", headers=h_data).json()
        assert sc_data["enforced"] is True and sc_data["has_subtree_scope"] is True
        assert units_by_ext["U-OFF-DATA"]["id"] in sc_data["allowed_unit_ids"]
        assert units_by_ext["U-OFF-SEC"]["id"] not in sc_data["allowed_unit_ids"]

        sc_orphan = client.get("/api/v1/org-chart/my-scope", headers=h_orphan).json()
        assert sc_orphan["enforced"] is True and sc_orphan["deny_all"] is True

        # Import a Process Dataset with deputy/office/assignee/case_id/row_id/status
        df = pd.DataFrame(
            [
                {"row_id": 1, "case_id": "C-101", "deputy_name": "معاونت فناوری اطلاعات", "office_name": "دفتر داده و هوش تجاری", "assignee_name": "کارشناس سارا", "step_name": "ثبت", "status": "درگردش", "amount": 100, "wait_hours": 5},
                {"row_id": 2, "case_id": "C-101", "deputy_name": "معاونت فناوری اطلاعات", "office_name": "دفتر داده و هوش تجاری", "assignee_name": "رئیس دفتر داده", "step_name": "تایید", "status": "خاتمه یافته", "amount": 100, "wait_hours": 10},
                {"row_id": 3, "case_id": "C-102", "deputy_name": "معاونت فناوری اطلاعات", "office_name": "دفتر داده و هوش تجاری", "assignee_name": "کارشناس سارا", "step_name": "ثبت", "status": "درگردش", "amount": 200, "wait_hours": 8},
                {"row_id": 4, "case_id": "C-201", "deputy_name": "معاونت فناوری اطلاعات", "office_name": "دفتر امنیت سایبری", "assignee_name": "رئیس دفتر امنیت", "step_name": "بازرسی", "status": "درگردش", "amount": 500, "wait_hours": 20},
            ]
        )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as w:
            df.to_excel(w, index=False)
        buf.seek(0)

        imp = client.post(
            "/api/v1/data-sources/files/import",
            files={"file": ("org_proc.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"dataset_name": "Org Scoped Cases"},
            headers=admin_headers,
        )
        assert imp.status_code == 200, imp.text
        ds_id = imp.json()["dataset_id"]

        # Create Dashboard & Widget to test RLS through actual widget execution!
        dash_r = client.post("/api/v1/dashboards", json={"title": "Org Security Dashboard"}, headers=admin_headers)
        assert dash_r.status_code == 200
        dash_id = dash_r.json()["id"]
        dash_detail = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()
        page_id = dash_detail["pages"][0]["id"]

        w_r = client.post(
            f"/api/v1/dashboards/{dash_id}/widgets",
            json={
                "page_id": page_id,
                "title": "آمار دفترها",
                "widget_type": "chart",
                "chart_type": "bar",
                "dataset_id": ds_id,
                "visual_spec": {
                    "x_field": "office_name",
                    "y_field": "amount",
                    "aggregation": "COUNT",
                    "analysis_unit": "row",
                    "case_id_field": "case_id",
                },
            },
            headers=admin_headers,
        )
        assert w_r.status_code == 200, w_r.text
        wid = w_r.json()["id"]

        # Grant dashboard & dataset view permissions via RBAC matrix so users can execute widgets; RLS must isolate data!
        for uid in (uid_dep, uid_data, uid_sec, uid_sara, uid_orphan):
            p1 = client.put(
                "/api/v1/rbac/permissions/matrix/set",
                json={
                    "subject_type": "user",
                    "subject_id": uid,
                    "resource_type": "dashboard",
                    "resource_id": dash_id,
                    "action": "view",
                    "effect": "allow",
                    "inherit_to_children": True,
                    "cascade_types": ["dashboard_page", "widget"],
                },
                headers=admin_headers,
            )
            assert p1.status_code == 200, p1.text
            p2 = client.put(
                "/api/v1/rbac/permissions/matrix/set",
                json={
                    "subject_type": "user",
                    "subject_id": uid,
                    "resource_type": "dataset",
                    "resource_id": ds_id,
                    "action": "view",
                    "effect": "allow",
                },
                headers=admin_headers,
            )
            assert p2.status_code == 200, p2.text

        def _run_as(hdrs: dict[str, str]) -> dict[str, int]:
            r = client.post(
                f"/api/v1/dashboards/widgets/{wid}/data",
                json={"active_filters": [], "cross_filters": [], "drill_stack": []},
                headers=hdrs,
            )
            assert r.status_code == 200, r.text
            rows = r.json()["rows"]
            return {str(row["office_name"]): int(row["value"]) for row in rows}

        # Admin sees all 4 rows across both offices
        assert _run_as(admin_headers) == {"دفتر داده و هوش تجاری": 3, "دفتر امنیت سایبری": 1}
        # Deputy IT sees BOTH subordinate offices (subtree)
        assert _run_as(h_dep) == {"دفتر داده و هوش تجاری": 3, "دفتر امنیت سایبری": 1}
        # Office Data Manager sees ONLY دفتر داده (NOT دفتر امنیت even though same deputy!)
        assert _run_as(h_data) == {"دفتر داده و هوش تجاری": 3}
        # Office Security Manager sees ONLY دفتر امنیت
        assert _run_as(h_sec) == {"دفتر امنیت سایبری": 1}
        # Staff Sara (self_only) sees ONLY her 2 assigned rows!
        assert _run_as(h_sara) == {"دفتر داده و هوش تجاری": 2}
        # Unassigned Orphan User fails closed -> 0 rows!
        assert _run_as(h_orphan) == {}

        # Public share on org-scoped dataset must fail closed!
        pub_r = client.put(
            f"/api/v1/dashboards/{dash_id}",
            json={"is_public": True},
            headers=admin_headers,
        )
        assert pub_r.status_code in (400, 403), pub_r.text
    finally:
        # Cleanup dynamic org source & units so later tests remain clean
        client.delete(f"/api/v1/org-chart/sources/{src_id}", headers=admin_headers)
        tree_cleanup = client.get("/api/v1/org-chart/tree", headers=admin_headers)
        if tree_cleanup.status_code == 200:
            for u_obj in tree_cleanup.json().get("units", []):
                client.delete(f"/api/v1/org-chart/units/{u_obj['id']}", headers=admin_headers)


def test_v2_enterprise_table_drill_grain_composite_filter_visibility_and_export(client, admin_headers):
    # Create dataset with multiple rows per case_id and distinct labels
    df = pd.DataFrame(
        [
            {"row_id": 1, "case_id": "REQ-1", "deputy": "معاونت الف", "office": "دفتر ۱", "status": "درگردش", "fee": 100.0},
            {"row_id": 2, "case_id": "REQ-1", "deputy": "معاونت الف", "office": "دفتر ۱", "status": "خاتمه یافته", "fee": 200.0},
            {"row_id": 3, "case_id": "REQ-2", "deputy": "معاونت الف", "office": "دفتر ۲", "status": "درگردش", "fee": 300.0},
            {"row_id": 4, "case_id": "REQ-3", "deputy": "معاونت ب", "office": "دفتر ۳", "status": "خاتمه یافته", "fee": 400.0},
        ]
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False)
    buf.seek(0)

    imp = client.post(
        "/api/v1/data-sources/files/import",
        files={"file": ("v2_features.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"dataset_name": "V2 Features Dataset"},
        headers=admin_headers,
    )
    assert imp.status_code == 200
    ds_id = imp.json()["dataset_id"]

    dash = client.post("/api/v1/dashboards", json={"title": "V2 Feature Matrix"}, headers=admin_headers).json()
    dash_id = dash["id"]
    dash_det = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()
    page_id = dash_det["pages"][0]["id"]

    # Widget 1: Bar chart with per-level drill analysis_unit ('row' -> 'case') and label_overrides
    w1_r = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        json={
            "page_id": page_id,
            "title": "تحلیل پرونده‌ها",
            "chart_type": "bar",
            "dataset_id": ds_id,
            "visual_spec": {
                "x_field": "deputy",
                "y_field": "fee",
                "aggregation": "COUNT",
                "analysis_unit": "row",
                "case_id_field": "case_id",
            },
            "label_overrides": {
                "title": "گزارش سفارشی معاونت",
                "columns": {"deputy": "نام معاونت", "value": "تعداد"},
                "values": {"معاونت الف": "معاونت اول"},
            },
            "root_analysis_unit": "row",
            "drill_hierarchy": [
                {"level": 0, "field": "deputy", "label": "معاونت"},
                {"level": 1, "field": "office", "label": "دفتر"},
            ],
            "drill_rules": [
                {"level": 0, "field": "deputy", "analysis_unit": "row", "sync_filters": True},
                {"level": 1, "field": "office", "analysis_unit": "case", "case_id_field": "case_id", "sync_filters": True},
            ],
        },
        headers=admin_headers,
    )
    assert w1_r.status_code == 200, w1_r.text
    w1 = w1_r.json()

    # Widget 2: Enterprise Table with footer aggregates & visibility rule hidden when status == 'خاتمه یافته'
    w2_r = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        json={
            "page_id": page_id,
            "title": "جدول جامع رکوردها",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {"raw_columns": ["case_id", "deputy", "office", "status", "fee"]},
            "table_settings": {
                "page_size": 2,
                "show_footer_totals": True,
                "footer_aggregations": {"fee": "SUM"},
                "column_labels": {"case_id": "کد پرونده", "fee": "کارمزد"},
            },
            "visibility_rules": {
                "enabled": True,
                "logic": "AND",
                "hide_mode": "collapse",
                "rules": [{"id": "r1", "type": "filter", "field_name": "status", "operator": "neq", "value": "خاتمه یافته"}],
            },
        },
        headers=admin_headers,
    )
    assert w2_r.status_code == 200, w2_r.text
    w2 = w2_r.json()

    # Test Drill Analysis Unit switch: Level 0 ('row') counts 3 rows for معاونت الف; Level 1 ('case') counts 2 unique cases across office!
    r0_resp = client.post(
        f"/api/v1/dashboards/widgets/{w1['id']}/data",
        json={"active_filters": [], "cross_filters": [], "drill_stack": []},
        headers=admin_headers,
    )
    assert r0_resp.status_code == 200, r0_resp.text
    r0 = r0_resp.json()
    m0 = {row["deputy"]: row["value"] for row in r0["rows"]}
    assert m0["معاونت الف"] == 3  # 3 rows

    r1_resp = client.post(
        f"/api/v1/dashboards/widgets/{w1['id']}/data",
        json={
            "active_filters": [],
            "cross_filters": [],
            "drill_stack": [{"field": "deputy", "value": "معاونت الف", "analysis_unit": "case"}],
        },
        headers=admin_headers,
    )
    assert r1_resp.status_code == 200, r1_resp.text
    r1 = r1_resp.json()
    assert r1["analysis_unit"] == "case"
    m1 = {row["office"]: row["value"] for row in r1["rows"]}
    # دفتر ۱ has 2 rows (REQ-1 twice) -> MUST count 1 unique case! دفتر ۲ has 1 case (REQ-2) -> 1!
    assert m1 == {"دفتر ۱": 1, "دفتر ۲": 1}

    # Test Composite AND/OR Nested Filter AST: (deputy == 'معاونت الف' AND fee >= 250) OR (deputy == 'معاونت ب')
    comp_ast = {
        "logic": "OR",
        "children": [
            {
                "logic": "AND",
                "children": [
                    {"field_name": "deputy", "operator": "eq", "value": "معاونت الف"},
                    {"field_name": "fee", "operator": "gte", "value": 250},
                ],
            },
            {"field_name": "deputy", "operator": "eq", "value": "معاونت ب"},
        ],
    }
    comp_resp = client.post(
        f"/api/v1/dashboards/widgets/{w1['id']}/data",
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "composite_filter": comp_ast},
        headers=admin_headers,
    )
    assert comp_resp.status_code == 200, comp_resp.text
    comp_r = comp_resp.json()
    m_comp = {row["deputy"]: row["value"] for row in comp_r["rows"]}
    assert m_comp == {"معاونت الف": 1, "معاونت ب": 1}  # Only REQ-2 (fee 300) and REQ-3 (fee 400)!

    # Test Enterprise Table Server Pagination + Global Footer Aggregates
    tbl_r = client.post(
        f"/api/v1/dashboards/widgets/{w2['id']}/table",
        json={"page": 1, "page_size": 2, "sort_by": "fee", "sort_dir": "desc"},
        headers=admin_headers,
    )
    assert tbl_r.status_code == 200, tbl_r.text
    tbl_j = tbl_r.json()
    assert tbl_j["total_rows"] == 4
    assert len(tbl_j["rows"]) == 2
    assert tbl_j["rows"][0]["fee"] == 400.0
    # Footer SUM across ALL 4 rows = 100+200+300+400 = 1000.0 (not just page 1!)
    assert tbl_j["summary_footer"]["fee"]["sum"] == pytest.approx(1000.0)
    assert tbl_j["summary_footer"]["fee"]["avg"] == pytest.approx(250.0)

    # Test Filtered Export with Label Overrides + Visibility Exclusion
    exp_csv = client.post(
        f"/api/v1/exports/dashboards/{dash_id}/csv",
        json={"active_filters": [{"field_name": "status", "operator": "eq", "value": "خاتمه یافته"}]},
        headers=admin_headers,
    )
    assert exp_csv.status_code == 200
    csv_txt = exp_csv.content.decode("utf-8-sig")
    # w1 overridden title & value override must appear; w2 must be excluded by visibility rule!
    assert "گزارش سفارشی معاونت" in csv_txt
    assert "نام معاونت" in csv_txt
    assert "معاونت اول" in csv_txt
    assert "جدول جامع رکوردها" not in csv_txt


def test_v2_duckdb_scale_60k_rows_zonemaps_and_table_performance(client, admin_headers):
    """Verifies >=25k zonemap optimization and sub-second/fast execution on 60,000 warehouse rows."""
    tbl_name = f"wh_v2_bench_{uuid.uuid4().hex[:8]}"
    warehouse.execute_raw(
        f'CREATE TABLE "{tbl_name}" AS '
        f"SELECT "
        f"  i AS row_id, "
        f"  'CASE-' || CAST((i % 15000) AS VARCHAR) AS case_id, "
        f"  'واحد ' || CAST((i % 12) AS VARCHAR) AS unit_name, "
        f"  CASE WHEN i % 2 = 0 THEN 'خاتمه یافته' ELSE 'درگردش' END AS status, "
        f"  CAST((i % 500) * 1.5 AS DOUBLE) AS metric_val "
        f"FROM range(60000) tbl(i)"
    )
    warehouse.optimize_table_zonemaps(tbl_name, candidate_sort_cols=["unit_name", "status", "case_id"])

    db = SessionLocal()
    try:
        org = db.query(Organization).first()
        ds = Dataset(
            organization_id=org.id,
            name="Scale Benchmark 60K",
            warehouse_table=tbl_name,
            row_count=60000,
            data_version=1,
            profile_json={"benchmark": True},
        )
        db.add(ds)
        db.flush()
        for fn, dt, st in [
            ("row_id", "integer", "dimension"),
            ("case_id", "string", "dimension"),
            ("unit_name", "string", "dimension"),
            ("status", "string", "dimension"),
            ("metric_val", "number", "measure"),
        ]:
            db.add(DatasetField(dataset_id=ds.id, field_name=fn, display_name=fn, data_type=dt, semantic_role=st))
        db.commit()
        ds_id = ds.id
    finally:
        db.close()

    dash = client.post("/api/v1/dashboards", json={"title": "Bench Dash"}, headers=admin_headers).json()
    dash_id = dash["id"]
    page_id = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()["pages"][0]["id"]
    w_r = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        json={
            "page_id": page_id,
            "title": "جدول ۶۰ هزار رکورد",
            "chart_type": "enterprise_table",
            "dataset_id": ds_id,
            "visual_spec": {"raw_columns": ["row_id", "case_id", "unit_name", "status", "metric_val"]},
            "table_settings": {"page_size": 50, "show_footer_totals": True},
        },
        headers=admin_headers,
    )
    assert w_r.status_code == 200, w_r.text
    w = w_r.json()

    t0 = time.perf_counter()
    res = client.post(
        f"/api/v1/dashboards/widgets/{w['id']}/table",
        json={"page": 40, "page_size": 50, "sort_by": "metric_val", "sort_dir": "desc"},
        headers=admin_headers,
    )
    elapsed = time.perf_counter() - t0
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total_rows"] == 60000
    assert len(body["rows"]) == 50
    assert elapsed < 3.0, f"60k table query took {elapsed:.2f}s"

    # Case-grain aggregation timing check
    w_case = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        json={
            "page_id": page_id,
            "title": "تجمیع پرونده 60k",
            "chart_type": "bar",
            "dataset_id": ds_id,
            "visual_spec": {"x_field": "unit_name", "y_field": "metric_val", "aggregation": "COUNT", "analysis_unit": "case", "case_id_field": "case_id"},
        },
        headers=admin_headers,
    ).json()
    t1 = time.perf_counter()
    rc = client.post(
        f"/api/v1/dashboards/widgets/{w_case['id']}/data",
        json={"active_filters": [], "cross_filters": [], "drill_stack": []},
        headers=admin_headers,
    )
    elapsed_case = time.perf_counter() - t1
    assert rc.status_code == 200
    assert sum(r["value"] for r in rc.json()["rows"]) == 15000
    assert elapsed_case < 3.0, f"60k case-grain aggregation took {elapsed_case:.2f}s"
