"""Comprehensive v1.5.0 Regression Suite covering all 9 Platform Audit & Hardening Axes."""

import io
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import openpyxl
import pytest

from app.database import SessionLocal
from app.engines.connectors import quote_safe_table_name
from app.engines.kpi_engine import _format_kpi_value
from app.engines.process_mining_v13 import suggest_step_mappings
from app.engines.warehouse import warehouse
from app.models.identity import UserSession, Role, User
from app.models.process_bpm import ProcessActivity, ProcessDatasetLink, ProcessDefinition, ProcessVersion


def _create_user_with_role(client, admin_headers, username: str, role_slug: str, password: str = "StrongTest!2026"):
    roles_res = client.get("/api/v1/rbac/roles", headers=admin_headers)
    assert roles_res.status_code == 200
    role_obj = next(r for r in roles_res.json()["roles"] if r["slug"] == role_slug)
    create_res = client.post(
        "/api/v1/rbac/users",
        headers=admin_headers,
        json={
            "username": username,
            "email": f"{username}@enterprise.local",
            "password": password,
            "full_name": f"Test {username}",
            "role_ids": [role_obj["id"]],
            "reason": "v1.5 test user creation",
        },
    )
    assert create_res.status_code == 200, create_res.text
    login_res = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert login_res.status_code == 200, login_res.text
    token = login_res.json()["access_token"]
    return create_res.json()["id"], {"Authorization": f"Bearer {token}"}


def _make_sqlite_file(db_name: str) -> str:
    tmp_dir = Path(__file__).resolve().parent.parent / "data" / "test_run"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_dir / db_name
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE SalesOrders (OrderId INTEGER PRIMARY KEY, CustomerName TEXT, Amount REAL, OrderDate TEXT)")
    cur.executemany(
        "INSERT INTO SalesOrders VALUES (?, ?, ?, ?)",
        [
            (1, "شرکت الف", 1500000.0, "2026-11-01"),
            (2, "شرکت ب", 2500000.0, "2026-11-02"),
            (3, "شرکت ج", 3500000.0, "2026-11-03"),
        ],
    )
    conn.commit()
    conn.close()
    return str(db_path)


def test_axis9_120min_idle_session_expiry_and_extend(client):
    login_res = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "Admin!2026"},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body.get("idle_timeout_seconds") == 7200
    assert body.get("idle_timeout_minutes") == 120
    assert body.get("warning_before_seconds") == 300
    token = body["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Passive session status check returns remaining_seconds <= 7200 without extending
    st1 = client.get("/api/v1/auth/session-status", headers={**headers, "X-Session-Check": "passive"})
    assert st1.status_code == 200
    st1_json = st1.json()
    assert st1_json["idle_timeout_seconds"] == 7200
    assert 7000 <= st1_json["remaining_seconds"] <= 7200
    assert st1_json["warning_active"] is False

    # Backdate last_activity_at by 7000s (remaining ~200s <= 300s warning) -> warning_active True, passive check MUST NOT reset timestamp
    db = SessionLocal()
    try:
        sess = (
            db.query(UserSession)
            .filter(UserSession.is_revoked.is_(False))
            .order_by(UserSession.created_at.desc())
            .first()
        )
        assert sess is not None
        target_ts = datetime.now(timezone.utc) - timedelta(seconds=7000)
        sess.last_activity_at = target_ts
        db.commit()
    finally:
        db.close()

    st2 = client.get("/api/v1/auth/session-status", headers={**headers, "X-Session-Check": "passive"})
    assert st2.status_code == 200
    assert st2.json()["warning_active"] is True
    assert st2.json()["remaining_seconds"] <= 220

    # Explicit extend returns a rotated bearer token & resets remaining_seconds back near 7200
    ext = client.post("/api/v1/auth/extend", headers=headers)
    assert ext.status_code == 200
    assert ext.json()["remaining_seconds"] >= 7100
    assert ext.json()["warning_active"] is False
    new_token = ext.json().get("access_token") or token
    headers = {"Authorization": f"Bearer {new_token}"}

    # Backdate past 7200s -> 401 SESSION_IDLE_EXPIRED
    db = SessionLocal()
    try:
        sess = db.query(UserSession).filter(UserSession.is_revoked.is_(False)).order_by(UserSession.created_at.desc()).first()
        sess.last_activity_at = datetime.now(timezone.utc) - timedelta(seconds=7210)
        db.commit()
    finally:
        db.close()

    expired = client.get("/api/v1/auth/session-status", headers={**headers, "X-Session-Check": "passive"})
    assert expired.status_code == 401
    exp_body = expired.json()
    assert exp_body.get("error_code") == "SESSION_IDLE_EXPIRED"


def test_axis4_central_error_center_request_id_and_client_reporting(client, admin_headers):
    # Request-ID echoed & structured error envelope returned
    custom_rid = f"req-{uuid.uuid4().hex[:10]}"
    err_res = client.get(
        "/api/v1/dashboards/nonexistent-dashboard-id",
        headers={**admin_headers, "X-Request-ID": custom_rid},
    )
    assert err_res.status_code == 404
    assert err_res.headers.get("X-Request-ID") == custom_rid
    err_body = err_res.json()
    assert err_body["request_id"] == custom_rid
    assert "error_code" in err_body
    assert "detail" in err_body

    # Client Error Reporting logs to SystemErrorLog
    client_rep = client.post(
        "/api/v1/monitoring/client-errors",
        headers=admin_headers,
        json={
            "component": "WidgetRenderer",
            "route": "/dashboards/demo",
            "error_code": "UI_RENDER_FAIL",
            "status_code": 500,
            "request_id": custom_rid,
            "message": "Simulated ECharts render error",
            "details": {"chart_type": "bar"},
        },
    )
    assert client_rep.status_code == 200, client_rep.text
    err_id = client_rep.json()["id"]

    # Admin lists and resolves error
    listed = client.get("/api/v1/monitoring/errors?source=frontend&resolved=false", headers=admin_headers)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert any(it["id"] == err_id and it["request_id"] == custom_rid for it in items)

    resolved = client.post(f"/api/v1/monitoring/errors/{err_id}/resolve", headers=admin_headers)
    assert resolved.status_code == 200
    assert resolved.json()["resolved"] is True

    # Viewer cannot inspect or resolve system errors
    _, viewer_headers = _create_user_with_role(client, admin_headers, f"v15_err_viewer_{uuid.uuid4().hex[:5]}", "report_viewer")
    assert client.get("/api/v1/monitoring/errors", headers=viewer_headers).status_code == 403
    assert client.post(f"/api/v1/monitoring/errors/{err_id}/resolve", headers=viewer_headers).status_code == 403


def test_axis2_and_axis7_data_source_quoting_materialize_and_etl_schema_widening(client, admin_headers):
    # Safe quoting preserves CamelCase and schema prefixes while rejecting SQL injection
    assert quote_safe_table_name("SalesOrders") == '"SalesOrders"'
    assert quote_safe_table_name("dbo.SalesOrders") == '"dbo"."SalesOrders"'
    with pytest.raises(ValueError):
        quote_safe_table_name("SalesOrders; DROP TABLE users;--")

    # Capabilities metadata exposed clearly
    sup = client.get("/api/v1/data-sources/supported-types", headers=admin_headers)
    assert sup.status_code == 200
    caps = sup.json()["capabilities"]
    assert caps["sqlite"]["full_extraction"] is True
    assert caps["mongodb"]["full_extraction"] is True

    # Register SQLite source & materialize SalesOrders into DuckDB Dataset
    db_path = _make_sqlite_file(f"v15_ds_{uuid.uuid4().hex[:8]}.sqlite")
    src_res = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={
            "name": f"v15 SQLite {uuid.uuid4().hex[:6]}",
            "source_type": "sqlite",
            "read_only": True,
            "config_json": {"file_path": db_path},
            "credentials": {},
        },
    )
    assert src_res.status_code == 200, src_res.text
    src_id = src_res.json()["id"]

    mat_res = client.post(
        f"/api/v1/data-sources/{src_id}/materialize-dataset",
        headers=admin_headers,
        json={"table_name": "SalesOrders", "dataset_name": "Materialized SalesOrders", "max_rows": 500},
    )
    assert mat_res.status_code == 200, mat_res.text
    assert mat_res.json()["row_count"] == 3
    ds_id = mat_res.json()["dataset_id"]

    # Query Builder can immediately read the materialized dataset using its registered fields
    ds_list = client.get("/api/v1/datasets", headers=admin_headers).json()
    ds_info = next(d for d in ds_list if d["id"] == ds_id)
    field_names = {f["field_name"] for f in ds_info["fields"]}
    cust_col = next(c for c in field_names if "customer" in c.lower())
    amt_col = next(c for c in field_names if "amount" in c.lower())
    q_res = client.post(
        "/api/v1/queries/execute-visual",
        headers=admin_headers,
        json={"dataset_id": ds_id, "visual_spec": {"x_field": cust_col, "y_field": amt_col, "aggregation": "SUM"}},
    )
    assert q_res.status_code == 200, q_res.text
    assert len(q_res.json()["rows"]) == 3

    # Axis 7: ETL auto_create_target_dataset + incremental watermark + merge schema widening
    pipe_res = client.post(
        "/api/v1/etl/pipelines",
        headers=admin_headers,
        json={
            "name": f"AutoTarget ETL {uuid.uuid4().hex[:5]}",
            "data_source_id": src_id,
            "auto_create_target_dataset": True,
            "target_dataset_name": f"ETL Auto Target {uuid.uuid4().hex[:5]}",
            "source_query": "SELECT OrderId, CustomerName, Amount, OrderDate FROM SalesOrders",
            "extract_mode": "incremental",
            "incremental_column": "OrderId",
            "primary_key_column": "OrderId",
        },
    )
    assert pipe_res.status_code == 200, pipe_res.text
    pipe_id = pipe_res.json()["id"]
    run1 = client.post(f"/api/v1/etl/pipelines/{pipe_id}/run", headers=admin_headers)
    assert run1.status_code == 200, run1.text
    assert run1.json()["rows_inserted"] == 3

    # Verify warehouse.load_dataframe(mode='merge') widens schema cleanly when new column arrives
    import pandas as pd

    tbl = f"widen_{uuid.uuid4().hex[:8]}"
    warehouse.load_dataframe(tbl, pd.DataFrame([{"id": 1, "name": "A"}]), mode="replace")
    res_widen = warehouse.load_dataframe(tbl, pd.DataFrame([{"id": 2, "name": "B", "region": "تهران"}]), mode="merge", pk_column="id")
    assert res_widen["inserted"] == 1
    desc_cols = [c["column_name"] for c in warehouse.describe_table(tbl)]
    assert "region" in desc_cols


def test_axis1_process_mining_jalali_persian_numerals_filters_and_mapping(client, admin_headers):
    import pandas as pd

    tbl = f"proc_v15_{uuid.uuid4().hex[:8]}"
    df = pd.DataFrame(
        [
            {"request_id": "R-1", "step_name": "ثبت درخواست", "wait_hours": "۱۲٫۵", "sla_hours": "24", "started_at": "1405/08/10", "assignee_name": "رضا", "status": "done"},
            {"request_id": "R-1", "step_name": "تایید مدیر", "wait_hours": "۴۸٫۰", "sla_hours": "12", "started_at": "1405/08/15", "assignee_name": "مریم", "status": "pending"},
            {"request_id": "R-2", "step_name": "ثبت درخواست", "wait_hours": "۳", "sla_hours": "24", "started_at": "1405/08/25", "assignee_name": "رضا", "status": "done"},
        ]
    )
    warehouse.load_dataframe(tbl, df, mode="replace")

    # Register dataset via SQLite/CSV import so Dataset record exists cleanly
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    imp = client.post(
        "/api/v1/data-sources/files/import",
        headers=admin_headers,
        files={"file": ("proc_v15.csv", io.BytesIO(csv_bytes), "text/csv")},
        data={"dataset_name": f"Proc V15 {uuid.uuid4().hex[:5]}", "async_mode": "false"},
    )
    assert imp.status_code == 200, imp.text
    ds_id = imp.json()["dataset_id"]

    # Create process with BPMN XML & link dataset
    proc_res = client.post(
        "/api/v1/processes",
        headers=admin_headers,
        json={"name": f"فرآیند تست v15 {uuid.uuid4().hex[:5]}", "category": "عملیاتی", "linked_dataset_id": ds_id},
    )
    assert proc_res.status_code == 200, proc_res.text
    pid = proc_res.json()["process"]["id"]

    link_res = client.post(
        f"/api/v1/processes/{pid}/dataset-link",
        headers=admin_headers,
        json={
            "source_mode": "offline_dataset",
            "dataset_id": ds_id,
            "column_mapping": {
                "activity": "step_name",
                "case_id": "request_id",
                "wait_hours": "wait_hours",
                "sla_hours": "sla_hours",
                "timestamp": "started_at",
                "actor": "assignee_name",
                "status": "status",
            },
        },
    )
    assert link_res.status_code == 200, link_res.text

    # Analyze with step_names + date_from/date_to (Jalali) filters
    an_res = client.post(
        f"/api/v1/processes/{pid}/analyze",
        headers=admin_headers,
        json={
            "source_mode": "offline_dataset",
            "date_from": "1405/08/12",
            "date_to": "1405/08/20",
            "step_names": ["تایید مدیر"],
        },
    )
    assert an_res.status_code == 200, an_res.text
    an_body = an_res.json()
    steps = an_body.get("steps", [])
    assert len(steps) == 1
    assert steps[0]["step_name"] == "تایید مدیر"
    assert abs(float(steps[0]["kpis"]["avg_wait_hours"]) - 48.0) < 0.2

    # suggest_step_mappings fails cleanly when column does not exist in dataset
    db = SessionLocal()
    try:
        admin_u = db.query(User).filter(User.username == "admin").first()
        pv = db.query(ProcessVersion).filter(ProcessVersion.process_id == pid).first()
        bad_link = ProcessDatasetLink(
            process_id=pid,
            organization_id=admin_u.organization_id,
            source_mode="offline_dataset",
            dataset_id=ds_id,
            column_mapping_json={"activity": "NONEXISTENT_STEP_COL"},
        )
        with pytest.raises(ValueError):
            suggest_step_mappings(db, user=admin_u, process_version=pv, link=bad_link)
    finally:
        db.close()


def test_axis3_security_file_preview_xlsx_jalali_and_replace_mode(client, admin_headers):
    col_res = client.post(
        "/api/v1/security-intel/collectors",
        headers=admin_headers,
        json={"name": f"v15 SOC File {uuid.uuid4().hex[:5]}", "source_type": "syslog_security_jsonl"},
    )
    assert col_res.status_code == 200
    col_id = col_res.json()["id"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["زمان رویداد", "نام تهدید", "وضعیت", "شدت", "کاربر", "میزبان", "آی پی"])
    ws.append(["1405/08/25 14:30:00", "Trojan.Win32.Dropper", "قرنطینه شد", "critical", "reza.karimi", "FIN-PC-01", "10.10.2.5"])
    ws.append(["1405/08/25 15:00:00", "BruteForce.SSH", "مسدود شد", "high", "reza.karimi", "AUTH-GW-01", "10.10.2.9"])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    prev = client.post(
        "/api/v1/security-intel/ingest/file/preview",
        headers=admin_headers,
        files={"file": ("soc_logs.xlsx", io.BytesIO(xlsx_bytes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200, prev.text
    pjson = prev.json()
    assert pjson["total_rows"] == 2
    assert pjson["format"] == "excel"

    mapping = {
        "timestamp": "زمان رویداد",
        "threat_name": "نام تهدید",
        "threat_status": "وضعیت",
        "severity": "شدت",
        "username": "کاربر",
        "hostname": "میزبان",
        "source_ip": "آی پی",
    }
    ing = client.post(
        "/api/v1/security-intel/ingest/file",
        headers=admin_headers,
        files={"file": ("soc_logs.xlsx", io.BytesIO(xlsx_bytes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"collector_id": col_id, "mapping_json": json.dumps(mapping), "async_mode": "false"},
    )
    assert ing.status_code == 200, ing.text
    assert ing.json()["ingested"] == 2


def test_axis5_axis6_axis8_viewer_isolation_ad_diagnostics_and_compact_formatting(client, admin_headers):
    # Axis 8: Clean 1K / 1M / 1B formatting without currency pollution
    assert _format_kpi_value(1500, format_type="number", unit="", abbreviate=True) == "1.5K"
    assert _format_kpi_value(2500000, format_type="number", unit="", abbreviate=True) == "2.5M"
    assert _format_kpi_value(3000000000, format_type="number", unit="", abbreviate=True) == "3B"
    assert "ریال" not in _format_kpi_value(2500000, format_type="number", unit="", abbreviate=True)

    # Axis 5 & 8: Viewer cannot mutate shared dashboard/widgets, but CAN save personal widget_overrides
    dash_list = client.get("/api/v1/dashboards", headers=admin_headers).json()
    assert len(dash_list) > 0
    dash_id = dash_list[0]["id"]
    dash_det = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()
    widget_id = dash_det["widgets"][0]["id"]

    viewer_id, viewer_headers = _create_user_with_role(client, admin_headers, f"v15_viewer_{uuid.uuid4().hex[:5]}", "report_viewer")
    # Grant explicit view permission on this dashboard for viewer
    perm_set = client.put(
        "/api/v1/rbac/permissions/matrix/set",
        headers=admin_headers,
        json={
            "subject_type": "user",
            "subject_id": viewer_id,
            "resource_type": "dashboard",
            "resource_id": dash_id,
            "action": "view",
            "effect": "allow",
            "reason": "Allow viewer to test personal state overrides",
        },
    )
    assert perm_set.status_code == 200

    # Viewer blocked from editing shared dashboard or switching shared widget chart
    assert client.put(f"/api/v1/dashboards/{dash_id}", headers=viewer_headers, json={"title": "Hacked"}).status_code == 403
    assert client.post(
        f"/api/v1/dashboards/widgets/{widget_id}/switch-chart",
        headers=viewer_headers,
        json={"target_chart_type": "pie"},
    ).status_code == 403
    assert client.get("/api/v1/data-sources", headers=viewer_headers).status_code == 403
    assert client.get("/api/v1/rbac/users", headers=viewer_headers).status_code == 403

    # Viewer saves non-destructive personal widget_overrides via /state
    ov_payload = {
        "active_page_id": dash_det["pages"][0]["id"],
        "filter_state": {},
        "drill_state": {},
        "widget_overrides": {
            widget_id: {
                "chart_type": "pie",
                "abbreviate_mode": "abbreviate",
                "sort_order": "desc",
                "top_n": 5,
            }
        },
    }
    st_put = client.put(f"/api/v1/dashboards/{dash_id}/state", headers=viewer_headers, json=ov_payload)
    assert st_put.status_code == 200
    st_get = client.get(f"/api/v1/dashboards/{dash_id}/state", headers=viewer_headers)
    assert st_get.status_code == 200
    assert st_get.json()["widget_overrides"][widget_id]["top_n"] == 5

    # Axis 6: AD connection supports scheduled policy & returns step-by-step diagnostics
    from app.engines.ad_ldap import get_mock_directory

    mock_cfg = get_mock_directory("corp.local")
    ad_res = client.post(
        "/api/v1/rbac/ad/connections",
        headers=admin_headers,
        json={
            "name": f"v15 AD Test {uuid.uuid4().hex[:4]}",
            "domain_name": "corp.local",
            "server_url": "ldap://127.0.0.1:389",
            "use_ldaps": False,
            "base_dn": "DC=corp,DC=local",
            "bind_dn": mock_cfg["bind_dn"],
            "bind_password": mock_cfg["bind_password"],
            "directory_mode": "mock_ad",
            "sync_policy": "scheduled",
            "selected_groups": [],
        },
    )
    assert ad_res.status_code == 200, ad_res.text
    ad_id = ad_res.json()["id"]
    test_res = client.post(f"/api/v1/rbac/ad/connections/{ad_id}/test", headers=admin_headers)
    assert test_res.status_code == 200, test_res.text
    tjson = test_res.json()
    assert tjson["ok"] is True
    assert len(tjson.get("diagnostics", {}).get("steps", [])) >= 2

    # Unreachable real LDAP connection also returns structured diagnostics steps rather than opaque error
    bad_ad_res = client.post(
        "/api/v1/rbac/ad/connections",
        headers=admin_headers,
        json={
            "name": f"v15 Bad LDAP {uuid.uuid4().hex[:4]}",
            "domain_name": "unreachable.local",
            "server_url": "ldap://127.0.0.1:3899",
            "use_ldaps": False,
            "base_dn": "DC=unreachable,DC=local",
            "bind_dn": "CN=svc,DC=unreachable,DC=local",
            "bind_password": "secret",
            "directory_mode": "ldap",
            "sync_policy": "scheduled",
            "selected_groups": [],
        },
    )
    assert bad_ad_res.status_code == 200, bad_ad_res.text
    bad_test = client.post(f"/api/v1/rbac/ad/connections/{bad_ad_res.json()['id']}/test", headers=admin_headers).json()
    assert bad_test["ok"] is False
    assert len(bad_test.get("diagnostics", {}).get("steps", [])) >= 1


def test_mssql_native_driver_tsql_schemas_200k_etl_and_delete(client, admin_headers, monkeypatch):
    from decimal import Decimal
    import uuid as _uuid
    import pymssql
    from app.core.sql_guard import validate_readonly_sql_ast
    from app.engines.composite_engine import build_composite_select_sql
    from app.engines.connectors import DataConnectorEngine
    from app.models.etl import EtlCheckpoint

    caps = DataConnectorEngine.get_driver_capabilities("mssql")
    assert caps["full_extraction"] is True
    assert caps["schema_browse"] is True
    assert caps["mode"] == "native"

    # T-SQL external schemas allowed when require_table_allowlist=False, system schemas remain blocked
    refs = validate_readonly_sql_ast(
        "SELECT * FROM [ERP_DWH].[DBO].[fact_referrals1405_10]",
        dialect="tsql",
        require_table_allowlist=False,
    )
    assert "fact_referrals1405_10" in refs
    for bad_tsql in (
        "SELECT * FROM sys.tables",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM master.dbo.spt_values",
        "DROP TABLE dbo.fact_referrals1405_10",
    ):
        with pytest.raises((ValueError, PermissionError)):
            validate_readonly_sql_ast(bad_tsql, dialect="tsql", require_table_allowlist=False)

    comp_sql = build_composite_select_sql(
        "mssql",
        {"base_table": "dbo.fact_referrals1405_10", "joins": [], "limit_rows": 500},
    )
    assert "SELECT TOP 500" in comp_sql
    assert "LIMIT" not in comp_sql.upper()

    # Create MSSQL DataSource
    src_res = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={
            "name": f"ERP_1405_{uuid.uuid4().hex[:4]}",
            "source_type": "mssql",
            "read_only": True,
            "config_json": {"host": "10.0.0.50", "port": 1433, "database": "ERP_DWH"},
            "credentials": {"username": "bi_reader", "password": "Secret!2026"},
        },
    )
    assert src_res.status_code == 200, src_res.text
    src_id = src_res.json()["id"]

    # Fake pymssql connection streaming 200,000 rows including UUID, Decimal & Persian text
    total_fake_rows = 200_000
    fixed_uid = _uuid.UUID("11111111-2222-3333-4444-555555555555")

    class _FakeCursor:
        def __init__(self):
            self.description = None
            self._rows = []
            self._idx = 0
            self._mode = ""

        def execute(self, sql, params=None):
            s = str(sql).strip().lower()
            self._idx = 0
            if s == "select 1":
                self._mode = "one"
                self.description = [("ok",)]
                self._rows = [(1,)]
            elif "information_schema.columns" in s:
                self._mode = "schema"
                self.description = [("TABLE_SCHEMA",), ("TABLE_NAME",), ("TABLE_TYPE",), ("COLUMN_NAME",), ("DATA_TYPE",)]
                self._rows = [
                    ("dbo", "fact_referrals1405_10", "BASE TABLE", "id", "int"),
                    ("dbo", "fact_referrals1405_10", "BASE TABLE", "ref_guid", "uniqueidentifier"),
                    ("dbo", "fact_referrals1405_10", "BASE TABLE", "dept", "nvarchar"),
                    ("dbo", "fact_referrals1405_10", "BASE TABLE", "amount", "decimal"),
                ]
            else:
                self._mode = "data"
                self.description = [("id",), ("ref_guid",), ("dept",), ("amount",)]

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def fetchall(self):
            return self._rows

        def fetchmany(self, size=5000):
            if self._mode != "data":
                rem = self._rows[self._idx :]
                self._idx = len(self._rows)
                return rem
            if self._idx >= total_fake_rows:
                return []
            end = min(self._idx + size, total_fake_rows)
            chunk = [(i, fixed_uid, "اورژانس", Decimal("125.50")) for i in range(self._idx + 1, end + 1)]
            self._idx = end
            return chunk

        def close(self):
            pass

    class _FakeConn:
        def cursor(self):
            return _FakeCursor()

        def close(self):
            pass

    monkeypatch.setattr(pymssql, "connect", lambda **kwargs: _FakeConn())

    test_res = client.post(f"/api/v1/data-sources/{src_id}/test", headers=admin_headers)
    assert test_res.status_code == 200
    assert test_res.json()["ok"] is True
    assert "pymssql" in test_res.json()["message"]

    schema_res = client.get(f"/api/v1/data-sources/{src_id}/schema", headers=admin_headers)
    assert schema_res.status_code == 200, schema_res.text
    tbl_names = [t["table_name"] for t in schema_res.json()["tables"]]
    assert "fact_referrals1405_10" in tbl_names

    pipe_res = client.post(
        "/api/v1/etl/pipelines",
        headers=admin_headers,
        json={
            "name": f"ERP_DWH.DBO.fact_referrals1405_10_{uuid.uuid4().hex[:4]}",
            "data_source_id": src_id,
            "auto_create_target_dataset": True,
            "target_dataset_name": f"Fact Referrals {uuid.uuid4().hex[:4]}",
            "source_query": "SELECT * FROM dbo.fact_referrals1405_10",
            "extract_mode": "full",
            "primary_key_column": "id",
        },
    )
    assert pipe_res.status_code == 200, pipe_res.text
    pid = pipe_res.json()["id"]

    run_res = client.post(f"/api/v1/etl/pipelines/{pid}/run", headers=admin_headers)
    assert run_res.status_code == 200, run_res.text
    rj = run_res.json()
    assert rj["status"] == "succeeded", rj
    assert rj["rows_extracted"] == 200_000
    assert rj["rows_inserted"] == 200_000
    assert rj["total_dataset_rows"] == 200_000

    with SessionLocal() as db:
        ckpt = db.query(EtlCheckpoint).filter(EtlCheckpoint.pipeline_id == pid).first()
        assert ckpt is not None
        assert ckpt.row_hashes_json == {}

    del_res = client.delete(f"/api/v1/etl/pipelines/{pid}", headers=admin_headers)
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "deleted"

