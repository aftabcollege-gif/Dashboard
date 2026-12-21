"""Comprehensive integration tests for Process Intelligence, BPMN Studio,
Dataset-Bound Schematics (XML/BPMN/Image Overlay + Hotspots + Rollback),
Persistent Widget Mapping, Multi-Dashboard Cache Invalidation, and Dual-Mode Step Monthly Usage."""

from __future__ import annotations

import io
import json
from PIL import Image
import pytest

from app.database import SessionLocal
from app.models.identity import Organization, Role, User, UserRole
from app.core.security import hash_password


def _upload_excel_bytes(client, headers, name: str, rows: list[dict]) -> str:
    import pandas as pd

    csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
    res = client.post(
        "/api/v1/data-sources/files/import",
        headers=headers,
        files={"file": (f"{name}.csv", csv_bytes, "text/csv")},
        data={"dataset_name": name},
    )
    assert res.status_code == 200, res.text
    return res.json()["dataset_id"]


def _create_dashboard_with_bpmn_widget(client, headers, title: str, ds_id: str, bpmn_config: dict | None = None) -> tuple[str, str]:
    d_res = client.post(
        "/api/v1/dashboards",
        headers=headers,
        json={"title": title, "description": "Redesign test"},
    )
    assert d_res.status_code == 200, d_res.text
    dash_id = d_res.json()["id"]
    detail = client.get(f"/api/v1/dashboards/{dash_id}", headers=headers).json()
    page_id = detail["pages"][0]["id"]

    w_res = client.post(
        f"/api/v1/dashboards/{dash_id}/widgets",
        headers=headers,
        json={
            "page_id": page_id,
            "title": f"BPMN - {title}",
            "chart_type": "bpmn",
            "dataset_id": ds_id,
            "layout_x": 0,
            "layout_y": 0,
            "layout_w": 12,
            "layout_h": 9,
            "visual_spec": {"bpmn_config": bpmn_config or {"heatmap_enabled": True}},
        },
    )
    assert w_res.status_code == 200, w_res.text
    return dash_id, w_res.json()["id"]


def _create_user_with_role(client, admin_headers, username: str, role_slug: str) -> dict:
    roles_res = client.get("/api/v1/rbac/roles", headers=admin_headers)
    assert roles_res.status_code == 200, roles_res.text
    role_obj = next(r for r in roles_res.json()["roles"] if r["slug"] == role_slug)
    res = client.post(
        "/api/v1/rbac/users",
        headers=admin_headers,
        json={
            "username": username,
            "email": f"{username}@redesign.local",
            "password": "TestUser!2026Strong",
            "full_name": f"Test {username}",
            "role_ids": [role_obj["id"]],
            "reason": "BPMN redesign RBAC test",
        },
    )
    assert res.status_code == 200, res.text
    lg = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "TestUser!2026Strong"},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert lg.status_code == 200, lg.text
    return {"Authorization": f"Bearer {lg.json()['access_token']}"}


def test_partial_pi_mapping_preserves_other_columns_and_explicit_clears(client, admin_headers):
    ds_id = _upload_excel_bytes(
        client,
        admin_headers,
        "partial_mapping_ds",
        [
            {
                "proc_col": "فروش",
                "case_col": "C-1",
                "act_col": "ثبت",
                "actor_col": "علی",
                "alt_actor": "رضا",
                "wait_col": 10.0,
                "sla_col": 24.0,
                "status_col": "در انتظار",
                "dt_col": "1403/07/01",
            },
            {
                "proc_col": "فروش",
                "case_col": "C-1",
                "act_col": "تایید",
                "actor_col": "مریم",
                "alt_actor": "سارا",
                "wait_col": 5.0,
                "sla_col": 12.0,
                "status_col": "خاتمه یافته",
                "dt_col": "1403/07/05",
            },
        ],
    )

    # 1. Save full mapping with custom units and status lists
    r1 = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/mapping",
        headers=admin_headers,
        json={
            "mapping": {
                "process_name": "proc_col",
                "case_id": "case_col",
                "activity": "act_col",
                "actor": "actor_col",
                "wait_hours": "wait_col",
                "sla_hours": "sla_col",
                "status": "status_col",
                "timestamp": "dt_col",
                "wait_unit": "minutes",
                "pending_status_values": ["در انتظار"],
                "finished_status_values": ["خاتمه یافته"],
            },
            "confirmed": True,
        },
    )
    assert r1.status_code == 200, r1.text
    j1 = r1.json()
    assert j1["mapping"]["activity"] == "act_col"
    assert j1["mapping"]["actor"] == "actor_col"
    assert j1["mapping"]["wait_unit"] == "minutes"
    assert j1["linked_dataset_id"] == ds_id
    assert j1["updated_by"] == "admin"
    assert j1["mapping_updated_at"] is not None

    # 2. Partial edit: update ONLY actor -> MUST NOT wipe activity, case_id, wait_hours, units, or status lists!
    r2 = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/mapping",
        headers=admin_headers,
        json={"mapping": {"actor": "alt_actor"}, "confirmed": True},
    )
    assert r2.status_code == 200, r2.text
    j2 = r2.json()
    assert j2["mapping"]["actor"] == "alt_actor"
    assert j2["mapping"]["activity"] == "act_col"
    assert j2["mapping"]["case_id"] == "case_col"
    assert j2["mapping"]["wait_hours"] == "wait_col"
    assert j2["mapping"]["sla_hours"] == "sla_col"
    assert j2["mapping"]["timestamp"] == "dt_col"
    assert j2["mapping"]["wait_unit"] == "minutes"
    assert j2["mapping"]["pending_status_values"] == ["در انتظار"]
    assert j2["mapping"]["finished_status_values"] == ["خاتمه یافته"]

    # 3. Explicit clear of actor (null) -> MUST stay None on GET /mapping (not auto-re-detected!)
    r3 = client.post(
        f"/api/v1/process-intelligence/datasets/{ds_id}/mapping",
        headers=admin_headers,
        json={"mapping": {"actor": None}, "confirmed": True},
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["mapping"]["actor"] is None

    g = client.get(f"/api/v1/process-intelligence/datasets/{ds_id}/mapping", headers=admin_headers)
    assert g.status_code == 200, g.text
    gj = g.json()
    assert gj["mapping"]["actor"] is None
    assert gj["mapping"]["activity"] == "act_col"
    assert gj["mapping"]["wait_hours"] == "wait_col"


def test_widget_bpmn_mapping_persistence_validation_and_explicit_clear(client, admin_headers):
    ds_id = _upload_excel_bytes(
        client,
        admin_headers,
        "widget_mapping_ds",
        [
            {
                "proc_col": "پشتیبانی",
                "req_id": "R-10",
                "step": "ثبت تیکت",
                "wait_a": 4.0,
                "wait_b": 40.0,
                "sla_h": 10.0,
                "assignee": "زهرا",
                "status": "درگردش",
                "dt": "1403/08/01",
            },
            {
                "proc_col": "پشتیبانی",
                "req_id": "R-10",
                "step": "حل مشکل",
                "wait_a": 8.0,
                "wait_b": 80.0,
                "sla_h": 10.0,
                "assignee": "کاوه",
                "status": "خاتمه",
                "dt": "1403/08/03",
            },
        ],
    )
    dash_id, wid = _create_dashboard_with_bpmn_widget(client, admin_headers, "Widget Map Dash", ds_id)

    # Save invalid column -> must return 400
    bad = client.put(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-mapping",
        headers=admin_headers,
        json={"wait_field": "does_not_exist_col"},
    )
    assert bad.status_code == 400, bad.text

    # Save valid custom mapping (wait_b instead of wait_a) + usage config
    ok = client.put(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-mapping",
        headers=admin_headers,
        json={
            "process_field": "proc_col",
            "step_field": "step",
            "request_id_field": "req_id",
            "wait_field": "wait_b",
            "sla_field": "sla_h",
            "assignee_field": "assignee",
            "status_field": "status",
            "entered_at_field": "dt",
            "usage_mode": "date_column",
            "usage_date_col": "dt",
            "usage_calendar": "jalali",
        },
    )
    assert ok.status_code == 200, ok.text

    # Confirm persisted in dashboard GET & reflected in widget execution
    d_detail = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()
    saved_w = next(w for w in d_detail["widgets"] if w["id"] == wid)
    assert saved_w["query"]["visual_spec"]["bpmn_config"]["wait_field"] == "wait_b"
    assert saved_w["query"]["visual_spec"]["bpmn_config"]["usage_calendar"] == "jalali"

    exec1 = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": False},
    )
    assert exec1.status_code == 200, exec1.text
    b1 = exec1.json()["bpmn_analytics"]
    assert b1["mapping"]["wait_field"] == "wait_b"
    assert b1["overall_metrics"]["event_based"]["avg_wait"] == 60.0
    col_meta = b1.get("available_columns_meta") or []
    assert any(m.get("field_name") == "wait_b" and m.get("name") == "wait_b" and m.get("display_name") for m in col_meta)

    # Explicit clear of sla_field -> stays None in mapping and reports no SLA
    clr = client.put(
        f"/api/v1/dashboards/widgets/{wid}/bpmn-mapping",
        headers=admin_headers,
        json={"sla_field": None},
    )
    assert clr.status_code == 200, clr.text
    exec2 = client.post(
        f"/api/v1/dashboards/widgets/{wid}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": False},
    )
    assert exec2.status_code == 200, exec2.text
    b2 = exec2.json()["bpmn_analytics"]
    assert b2["mapping"]["sla_field"] is None
    assert b2["mapping"]["wait_field"] == "wait_b"


def test_dataset_bound_schematics_xml_bpmn_image_hotspots_rollback_and_multi_dash_sync(client, admin_headers):
    ds_id = _upload_excel_bytes(
        client,
        admin_headers,
        "schematic_sync_ds",
        [
            {"process_name": "فرآیند تدارکات", "object_id": "P-1", "step_name": "ثبت نیاز", "wait_hours": 6.0, "status": "درگردش", "entered_at": "1403/07/02", "mah": "مهر", "sal": 1403},
            {"process_name": "فرآیند تدارکات", "object_id": "P-1", "step_name": "تایید خرید", "wait_hours": 18.0, "status": "درگردش", "entered_at": "1403/08/10", "mah": "آبان", "sal": 1403},
            {"process_name": "فرآیند تدارکات", "object_id": "P-2", "step_name": "ثبت نیاز", "wait_hours": 4.0, "status": "خاتمه", "entered_at": "1403/08/11", "mah": "آبان", "sal": 1403},
            {"process_name": "فرآیند مرخصی", "object_id": "L-1", "step_name": "درخواست مرخصی", "wait_hours": 2.0, "status": "خاتمه", "entered_at": "1403/07/05", "mah": "مهر", "sal": 1403},
        ],
    )
    dash_a, wid_a = _create_dashboard_with_bpmn_widget(client, admin_headers, "Dash A Sync", ds_id)
    dash_b, wid_b = _create_dashboard_with_bpmn_widget(client, admin_headers, "Dash B Sync", ds_id)

    # Multi-process dataset: initial Level 1 Overview
    res_l1 = client.post(
        f"/api/v1/dashboards/widgets/{wid_a}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": False},
    )
    assert res_l1.status_code == 200, res_l1.text
    b_l1 = res_l1.json()["bpmn_analytics"]
    assert b_l1["primary_display_level"] == "processes_overview"
    assert len(b_l1["processes"]) == 2
    assert len(b_l1["processes"][0].get("steps_preview", [])) >= 1

    # Warm Dash B cache for "فرآیند تدارکات"
    warm_b = client.post(
        f"/api/v1/dashboards/widgets/{wid_b}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": True, "bpmn_process_name": "فرآیند تدارکات"},
    )
    assert warm_b.status_code == 200
    warm_b2 = client.post(
        f"/api/v1/dashboards/widgets/{wid_b}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": True, "bpmn_process_name": "فرآیند تدارکات"},
    )
    assert warm_b2.json()["cache_hit"] is True

    # 1. Generic non-BPMN XML upload -> converted cleanly to BPMN 2.0 + BPMNDI
    generic_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <workflow name="\xd9\x81\xd8\xb1\xd8\xa2\xdb\x8c\xd9\x86\xd8\xaf \xd8\xaa\xd8\xaf\xd8\xa7\xd8\xb1\xda\xa9\xd8\xa7\xd8\xaa">
      <step id="n1" name="\xd8\xab\xd8\xa8\xd8\xaa \xd9\x86\xdb\x8c\xd8\xa7\xd8\xb2" type="userTask"/>
      <step id="n2" name="\xd8\xaa\xd8\xa7\xdb\x8c\xdb\x8c\xd8\xaf \xd8\xae\xd8\xb1\xdb\x8c\xd8\xaf" type="userTask"/>
      <transition from="n1" to="n2" label="\xd8\xa7\xd8\xb1\xd8\xb3\xd8\xa7\xd9\x84"/>
    </workflow>"""
    imp_xml = client.post(
        "/api/v1/processes/import-xml-file",
        headers=admin_headers,
        files={"file": ("proc.xml", io.BytesIO(generic_xml), "application/xml")},
        data={"dataset_id": ds_id, "source_process_name": "فرآیند تدارکات"},
    )
    assert imp_xml.status_code == 200, imp_xml.text
    jx = imp_xml.json()
    assert jx["source_format"] == "generic_xml_converted"
    assert "BPMNShape" in jx["bpmn_xml"]
    proc_id = jx["process_id"]
    ver1_id = jx["version_id"]

    # Dash B with use_cache=True MUST detect updated schematic automatically (cache invalidated via bpmn_meta_tokens)!
    sync_b = client.post(
        f"/api/v1/dashboards/widgets/{wid_b}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": True, "bpmn_process_name": "فرآیند تدارکات"},
    )
    assert sync_b.status_code == 200, sync_b.text
    assert sync_b.json()["cache_hit"] is False
    b_sync = sync_b.json()["bpmn_analytics"]
    sch_b = next(s for s in b_sync["schematics"] if s["source_process_name"] == "فرآیند تدارکات")
    assert sch_b["schematic_mode"] == "xml_imported"
    assert "ثبت نیاز" in sch_b["bpmn_xml"]

    # 2. Malicious SVG upload blocked cleanly
    bad_svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script><rect width='10' height='10'/></svg>"
    bad_svg_res = client.post(
        "/api/v1/processes/bind-image-overlay",
        headers=admin_headers,
        files={"file": ("evil.svg", io.BytesIO(bad_svg), "image/svg+xml")},
        data={"dataset_id": ds_id, "source_process_name": "فرآیند تدارکات"},
    )
    assert bad_svg_res.status_code in (400, 422), bad_svg_res.text

    # 3. Valid PNG Image Overlay upload -> v2 with schematic_mode="image_overlay" + preserved original image
    img_buf = io.BytesIO()
    Image.new("RGB", (600, 300), color=(240, 244, 248)).save(img_buf, format="PNG")
    img_buf.seek(0)
    up_img = client.post(
        "/api/v1/processes/bind-image-overlay",
        headers=admin_headers,
        files={"file": ("diagram.png", img_buf, "image/png")},
        data={"dataset_id": ds_id, "source_process_name": "فرآیند تدارکات"},
    )
    assert up_img.status_code == 200, up_img.text
    ji = up_img.json()
    assert ji["schematic_mode"] == "image_overlay"
    ver2_id = ji["version_id"]

    # Update clickable image hotspot regions on v2
    reg_res = client.put(
        f"/api/v1/processes/{proc_id}/versions/{ver2_id}/image-regions",
        headers=admin_headers,
        json={
            "regions": [
                {
                    "id": "reg_1",
                    "label": "ناحیه ثبت",
                    "step_name": "ثبت نیاز",
                    "shape": "rect",
                    "x_pct": 10,
                    "y_pct": 20,
                    "w_pct": 25,
                    "h_pct": 30,
                }
            ]
        },
    )
    assert reg_res.status_code == 200, reg_res.text

    # Both Dash A & Dash B immediately reflect image_overlay + hotspot region even with use_cache=True!
    sync_a = client.post(
        f"/api/v1/dashboards/widgets/{wid_a}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": True, "bpmn_process_name": "فرآیند تدارکات"},
    )
    assert sync_a.status_code == 200, sync_a.text
    b_a = sync_a.json()["bpmn_analytics"]
    sch_a = next(s for s in b_a["schematics"] if s["source_process_name"] == "فرآیند تدارکات")
    assert sch_a["schematic_mode"] == "image_overlay"
    assert len(sch_a["image_regions"]) == 1
    assert sch_a["image_regions"][0]["step_name"] == "ثبت نیاز"

    # 4. Non-destructive rollback back to v1 (XML model) -> Dash B sees xml_imported again!
    rb = client.post(
        f"/api/v1/processes/{proc_id}/versions/{ver1_id}/activate",
        headers=admin_headers,
    )
    assert rb.status_code == 200, rb.text
    assert rb.json()["version_number"] == 1
    sync_b_rb = client.post(
        f"/api/v1/dashboards/widgets/{wid_b}/data",
        headers=admin_headers,
        json={"active_filters": [], "cross_filters": [], "drill_stack": [], "use_cache": True, "bpmn_process_name": "فرآیند تدارکات"},
    )
    assert sync_b_rb.status_code == 200
    sch_b_rb = next(s for s in sync_b_rb.json()["bpmn_analytics"]["schematics"] if s["source_process_name"] == "فرآیند تدارکات")
    assert sch_b_rb["schematic_mode"] == "xml_imported"

    # 5. Dual-Mode Step Monthly Usage (Jalali Date Column AND Persian Month+Year Columns)
    d_date = client.post(
        f"/api/v1/dashboards/widgets/{wid_a}/bpmn-drill",
        headers=admin_headers,
        json={
            "step_name": "ثبت نیاز",
            "process_name": "فرآیند تدارکات",
            "usage_mode": "date_column",
            "usage_date_col": "entered_at",
            "usage_calendar": "auto",
        },
    )
    assert d_date.status_code == 200, d_date.text
    dj = d_date.json()
    smu_d = dj["step_monthly_usage"]
    assert smu_d["mode"] == "date_column"
    assert smu_d["calendar"] == "jalali"
    periods_d = [b["period_key"] for b in smu_d["buckets"]]
    assert periods_d == ["1403-07", "1403-08"]

    d_month = client.post(
        f"/api/v1/dashboards/widgets/{wid_a}/bpmn-drill",
        headers=admin_headers,
        json={
            "step_name": "ثبت نیاز",
            "process_name": "فرآیند تدارکات",
            "usage_mode": "month_column",
            "usage_month_col": "mah",
            "usage_year_col": "sal",
        },
    )
    assert d_month.status_code == 200, d_month.text
    dmj = d_month.json()
    smu_m = dmj["step_monthly_usage"]
    assert smu_m["mode"] == "month_column"
    periods_m = [b["period_key"] for b in smu_m["buckets"]]
    assert periods_m == ["1403-07", "1403-08"]


def test_viewer_cannot_persist_widget_mapping_or_layout(client, admin_headers):
    ds_id = _upload_excel_bytes(
        client,
        admin_headers,
        "viewer_rbac_ds",
        [{"proc": "P1", "cid": "1", "step": "S1", "wait": 5.0, "status": "درگردش", "dt": "2025-01-10"}],
    )
    dash_id, wid = _create_dashboard_with_bpmn_widget(client, admin_headers, "RBAC Dash", ds_id)
    viewer_headers = _create_user_with_role(client, admin_headers, "redesign_viewer_1", "report_viewer")

    assert (
        client.put(
            f"/api/v1/dashboards/widgets/{wid}/bpmn-mapping",
            headers=viewer_headers,
            json={"wait_field": "wait"},
        ).status_code
        == 403
    )
    detail = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers).json()
    page_id = detail["pages"][0]["id"]
    assert (
        client.put(
            f"/api/v1/dashboards/{dash_id}/layout",
            headers=viewer_headers,
            json={"page_id": page_id, "items": [{"i": wid, "x": 2, "y": 2, "w": 6, "h": 6}]},
        ).status_code
        == 403
    )
