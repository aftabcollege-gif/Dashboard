"""Comprehensive v1.4.0 End-to-End Integration & Security Regression Suite."""

from datetime import datetime, timedelta, timezone
import io
import sqlite3
import uuid
from pathlib import Path

from app.config import settings


def _make_test_sqlite_db(filename: str) -> str:
    now_utc = datetime.now(timezone.utc)
    ts1 = (now_utc - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ts2 = (now_utc - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    db_dir = Path(settings.SAMPLE_ERP_DB_PATH).resolve().parent
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / filename
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE security_logs_ext (
            detected_at TEXT,
            log_source TEXT,
            threat_name TEXT,
            threat_type TEXT,
            malware_type TEXT,
            event_status TEXT,
            severity_level TEXT,
            src_ip TEXT,
            dst_ip TEXT,
            dst_port INTEGER,
            host_name TEXT,
            user_name TEXT,
            action_taken TEXT,
            raw_msg TEXT
        )
        """
    )
    cur.executemany(
        "INSERT INTO security_logs_ext VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                ts1,
                "EDR-SQL",
                "LockBit Ransomware Dropper",
                "باج‌افزار",
                "Ransomware",
                "مسدود شد",
                "critical",
                "185.10.20.30",
                "10.0.1.50",
                445,
                "fin-srv-01",
                "ali.rezaei",
                "quarantine",
                "EDR quarantined suspicious binary svchost_tmp.exe",
            ),
            (
                ts2,
                "EDR-SQL",
                "CobaltStrike Beacon",
                "کنترل و فرمان",
                "RAT/Trojan",
                "فعال",
                "high",
                "192.168.50.14",
                "45.12.90.11",
                443,
                "app-node-02",
                "sara.mohammadi",
                "alert",
                "Outbound C2 beacon traffic detected",
            ),
        ],
    )

    cur.execute(
        """
        CREATE TABLE process_events_ext (
            request_id TEXT,
            step_name TEXT,
            entered_at TEXT,
            wait_hours REAL,
            sla_hours REAL,
            assignee_name TEXT,
            status TEXT
        )
        """
    )
    cur.executemany(
        "INSERT INTO process_events_ext VALUES (?,?,?,?,?,?,?)",
        [
            ("EXT-1001", "ثبت درخواست خرید", "2026-11-10T08:00:00Z", 1.5, 4.0, "کارشناس ۱", "completed"),
            ("EXT-1001", "بررسی مالی", "2026-11-10T10:00:00Z", 6.0, 4.0, "مدیر مالی", "completed"),
            ("EXT-1002", "ثبت درخواست خرید", "2026-11-11T09:00:00Z", 2.0, 4.0, "کارشناس ۲", "completed"),
            ("EXT-1002", "بررسی مالی", "2026-11-11T12:00:00Z", 5.5, 4.0, "مدیر مالی", "pending"),
        ],
    )

    cur.execute("CREATE TABLE lookup_branches (branch_code TEXT, branch_title TEXT)")
    cur.executemany(
        "INSERT INTO lookup_branches VALUES (?,?)",
        [
            ("BR-THR", "شعبه مرکزی تهران"),
            ("BR-ISF", "شعبه اصفهان"),
            ("BR-SHZ", "شعبه شیراز"),
        ],
    )
    conn.commit()
    conn.close()
    return str(db_path)


def test_v14_about_and_migration_version(client, admin_headers):
    from app.version import APP_VERSION, PREVIOUS_VERSION, SCHEMA_HEAD_TARGET

    res = client.get("/api/v1/about", headers=admin_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["version"] == APP_VERSION == "2.0.0"
    assert body["previous_version"] == PREVIOUS_VERSION == "1.5.0"
    assert body["schema_target"] == SCHEMA_HEAD_TARGET == "0013_enterprise_v2_comprehensive"


def test_security_intel_connectors_14_fields_malware_type_and_restore(client, admin_headers):
    # 1. Field schema exposes all 14 standard security fields including malware_type
    sch = client.get("/api/v1/security-intel/field-schema", headers=admin_headers)
    assert sch.status_code == 200
    keys = [f["key"] for f in sch.json()["standard_fields"]]
    assert sch.json()["total_fields"] == 14
    assert "malware_type" in keys
    assert "timestamp" in keys
    assert "event_description" in keys

    # 2. Register SQLite DataSource & test connection
    db_path = _make_test_sqlite_db(f"v14_sec_{uuid.uuid4().hex[:8]}.sqlite")
    ds_res = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={
            "name": "External SQLite SOC DB",
            "source_type": "sqlite",
            "read_only": True,
            "config_json": {"file_path": db_path},
            "credentials": {},
        },
    )
    assert ds_res.status_code == 200
    data_source_id = ds_res.json()["id"]

    avail = client.get("/api/v1/security-intel/available-sources", headers=admin_headers)
    assert avail.status_code == 200
    assert any(s["id"] == data_source_id for s in avail.json()["online_data_sources"])

    # 3. Inspect online SQLite source & verify 14-field auto-suggestion
    insp = client.post(
        "/api/v1/security-intel/source-connections/inspect",
        headers=admin_headers,
        json={
            "source_mode": "online_db",
            "data_source_id": data_source_id,
            "table_or_view": "security_logs_ext",
        },
    )
    assert insp.status_code == 200
    insp_data = insp.json()
    assert insp_data["source_mode"] == "online_db"
    assert len(insp_data["sample_rows"]) == 2
    sugg = insp_data["suggested_mapping"]
    assert sugg.get("timestamp") == "detected_at"
    assert sugg.get("malware_type") == "malware_type"

    # 4. Reject destructive SQL query on creation
    bad_conn = client.post(
        "/api/v1/security-intel/source-connections",
        headers=admin_headers,
        json={
            "name": "Bad Write SQL",
            "source_mode": "online_db",
            "data_source_id": data_source_id,
            "sql_query": "DROP TABLE security_logs_ext",
            "field_mapping": sugg,
        },
    )
    assert bad_conn.status_code == 422

    # 5. Create valid online source connection & sync events
    conn_res = client.post(
        "/api/v1/security-intel/source-connections",
        headers=admin_headers,
        json={
            "name": "اتصال SOC SQLite",
            "source_mode": "online_db",
            "source_category": "database",
            "data_source_id": data_source_id,
            "table_or_view": "security_logs_ext",
            "field_mapping": sugg,
            "mapping_confidence": insp_data.get("confidence", {}),
        },
    )
    assert conn_res.status_code == 200
    conn_id = conn_res.json()["id"]

    sync1 = client.post(
        f"/api/v1/security-intel/source-connections/{conn_id}/sync?max_rows=500",
        headers=admin_headers,
    )
    assert sync1.status_code == 200
    assert sync1.json()["ingested"] == 2
    assert sync1.json()["deduplicated"] == 0

    # Re-sync deduplicates identically
    sync2 = client.post(
        f"/api/v1/security-intel/source-connections/{conn_id}/sync?max_rows=500",
        headers=admin_headers,
    )
    assert sync2.status_code == 200
    assert sync2.json()["ingested"] == 0
    assert sync2.json()["deduplicated"] == 2

    # 6. Verify malware_type & source_provenance persisted on events & overview
    evs = client.get("/api/v1/security-intel/events?limit=20", headers=admin_headers)
    assert evs.status_code == 200
    matching_evs = [e for e in evs.json()["events"] if e.get("malware_type") in ("Ransomware", "RAT/Trojan")]
    assert len(matching_evs) >= 2
    assert matching_evs[0]["source_provenance"].get("source_mode") == "online_db"

    ov = client.get("/api/v1/security-intel/overview?hours=720", headers=admin_headers)
    assert ov.status_code == 200
    assert any(m["malware_type"] == "Ransomware" for m in ov.json().get("malware_type_breakdown", []))

    # 7. Offline dataset inspect + sync
    ts_csv = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    csv_bytes = (
        "detected_at,threat_name,malware_type,status,severity,hostname,username,message\n"
        f"{ts_csv},PowerShell C2,Fileless,قرنطینه شد,high,ws-09,reza,Blocked suspicious PS script\n"
    ).encode("utf-8")
    up_ds = client.post(
        "/api/v1/data-sources/files/import",
        headers=admin_headers,
        files={"file": ("sec_offline.csv", io.BytesIO(csv_bytes), "text/csv")},
        data={"dataset_name": "دیتاست لاگ امنیتی آفلاین"},
    )
    assert up_ds.status_code == 200
    offline_ds_id = up_ds.json().get("dataset_id") or up_ds.json().get("id")

    off_insp = client.post(
        "/api/v1/security-intel/source-connections/inspect",
        headers=admin_headers,
        json={"source_mode": "offline_dataset", "dataset_id": offline_ds_id},
    )
    assert off_insp.status_code == 200
    assert off_insp.json()["suggested_mapping"]["malware_type"] == "malware_type"

    off_conn = client.post(
        "/api/v1/security-intel/source-connections",
        headers=admin_headers,
        json={
            "name": "اتصال دیتاست آفلاین امنیت",
            "source_mode": "offline_dataset",
            "source_category": "excel_csv",
            "dataset_id": offline_ds_id,
            "field_mapping": off_insp.json()["suggested_mapping"],
        },
    )
    assert off_conn.status_code == 200
    off_sync = client.post(
        f"/api/v1/security-intel/source-connections/{off_conn.json()['id']}/sync",
        headers=admin_headers,
    )
    assert off_sync.status_code == 200
    assert off_sync.json()["ingested"] == 1

    # 8. Soft-delete + restore lifecycle
    del_res = client.delete(f"/api/v1/security-intel/source-connections/{conn_id}", headers=admin_headers)
    assert del_res.status_code == 200
    active_list = client.get("/api/v1/security-intel/source-connections", headers=admin_headers).json()
    assert all(c["id"] != conn_id for c in active_list)
    with_deleted = client.get("/api/v1/security-intel/source-connections?include_deleted=true", headers=admin_headers).json()
    assert any(c["id"] == conn_id and c["is_deleted"] for c in with_deleted)

    rest_res = client.post(f"/api/v1/security-intel/source-connections/{conn_id}/restore", headers=admin_headers)
    assert rest_res.status_code == 200
    assert rest_res.json()["is_deleted"] is False


def test_bpmn_validation_gate_studio_import_external_db_and_versioned_annotations(client, admin_headers):
    # 1. Create process with disconnected BPMN graph -> draft saves with structured issues, publish fails
    bad_bpmn = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" id="Defs_Bad" targetNamespace="http://bpmn.io/schema/bpmn">
  <process id="Proc_Bad" isExecutable="false">
    <startEvent id="Start_1" name="شروع" />
    <userTask id="Task_1" name="ثبت" />
    <userTask id="Task_Orphan" name="گام معلق" />
    <sequenceFlow id="Flow_1" sourceRef="Start_1" targetRef="Task_1" />
  </process>
</definitions>"""
    proc_res = client.post(
        "/api/v1/processes",
        headers=admin_headers,
        json={"name": "تست اعتبارسنجی BPMN", "category": "عملیات"},
    )
    assert proc_res.status_code == 200
    pid = proc_res.json()["process"]["id"]
    vid = proc_res.json()["version"]["id"]

    put_bad = client.put(
        f"/api/v1/processes/{pid}/versions/{vid}/xml",
        headers=admin_headers,
        json={"bpmn_xml": bad_bpmn},
    )
    assert put_bad.status_code == 200
    val = put_bad.json()["validation"]
    assert val["publishable"] is False
    assert len(val["structural_errors"]) >= 1
    assert any(i["severity"] == "error" for i in val["issues"])

    pub_fail = client.post(
        f"/api/v1/processes/{pid}/versions/{vid}/publish",
        headers=admin_headers,
        json={"changelog": "انتشار نامعتبر"},
    )
    assert pub_fail.status_code in (400, 422)

    # 2. Import graph payload from Dashboard BPMN viewer -> creates valid editable Studio process
    imp = client.post(
        "/api/v1/processes/import-from-graph",
        headers=admin_headers,
        json={
            "name": "فرآیند واردشده از داشبورد",
            "nodes": [
                {"id": "n1", "label": "شروع", "type": "startEvent", "x": 80, "y": 140},
                {"id": "n2", "label": "ثبت درخواست خرید", "type": "userTask", "x": 240, "y": 140},
                {"id": "n3", "label": "بررسی مالی", "type": "userTask", "x": 420, "y": 140},
                {"id": "n4", "label": "پایان", "type": "endEvent", "x": 600, "y": 140},
            ],
            "flows": [
                {"source": "n1", "target": "n2"},
                {"source": "n2", "target": "n3"},
                {"source": "n3", "target": "n4"},
            ],
        },
    )
    assert imp.status_code == 200
    imp_pid = imp.json()["process"]["id"]
    imp_vid = imp.json()["version"]["id"]
    imp_xml = imp.json()["version"]["bpmn_xml"]
    assert "<bpmn:process " in imp_xml or "<process " in imp_xml
    assert "<bpmn:startEvent " in imp_xml
    assert "<bpmn:endEvent " in imp_xml

    # 3. Strict failure when running analyze with no linked dataset/events (no fake KPI fallback)
    no_data = client.post(
        f"/api/v1/processes/{imp_pid}/analyze",
        headers=admin_headers,
        json={"source_mode": "offline_dataset"},
    )
    assert no_data.status_code in (400, 422)

    # 4. External DB inspect + dataset-link + 18-KPI mining from SQLite
    db_path = _make_test_sqlite_db(f"v14_proc_{uuid.uuid4().hex[:8]}.sqlite")
    ds_res = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={
            "name": "External SQLite Process DB",
            "source_type": "sqlite",
            "read_only": True,
            "config_json": {"file_path": db_path},
            "credentials": {},
        },
    )
    assert ds_res.status_code == 200
    ext_src_id = ds_res.json()["id"]

    ext_insp = client.post(
        "/api/v1/processes/external-db/inspect",
        headers=admin_headers,
        json={"data_source_id": ext_src_id, "table_or_query": "process_events_ext"},
    )
    assert ext_insp.status_code == 200
    assert ext_insp.json()["suggested_column_mapping"]["activity"] == "step_name"
    assert len(ext_insp.json()["sample_rows"]) == 4

    link_res = client.post(
        f"/api/v1/processes/{imp_pid}/dataset-link",
        headers=admin_headers,
        json={
            "source_mode": "external_db",
            "data_source_id": ext_src_id,
            "table_or_query": "process_events_ext",
            "process_version_id": imp_vid,
            "column_mapping": ext_insp.json()["suggested_column_mapping"],
        },
    )
    assert link_res.status_code == 200
    link_id = link_res.json()["link_id"]

    sug_res = client.get(
        f"/api/v1/processes/{imp_pid}/step-mappings/suggest?link_id={link_id}",
        headers=admin_headers,
    )
    assert sug_res.status_code == 200
    assert len(sug_res.json()["suggestions"]) >= 2

    an_res = client.post(
        f"/api/v1/processes/{imp_pid}/analyze",
        headers=admin_headers,
        json={"process_version_id": imp_vid, "link_id": link_id, "source_mode": "external_db"},
    )
    assert an_res.status_code == 200
    an_body = an_res.json()
    assert an_body["total_cases"] == 2
    assert an_body["source_provenance"]["source_mode"] == "external_db"

    # 5. Versioned Analytical Annotation edit + revert
    ann_create = client.post(
        "/api/v1/processes/annotations",
        headers=admin_headers,
        json={
            "domain": "process_intel",
            "target_ref_id": imp_pid,
            "layer_type": "hypothesis",
            "title": "گلوگاه مرحله بررسی مالی",
            "payload": {"step": "بررسی مالی", "note": "تراکم انتهای ماه"},
            "reason": "تحلیل تاخیر بیش از SLA",
        },
    )
    assert ann_create.status_code == 200
    ann_v1_id = ann_create.json()["id"]
    assert ann_create.json()["version_number"] == 1

    ann_edit = client.put(
        f"/api/v1/processes/annotations/{ann_v1_id}",
        headers=admin_headers,
        json={
            "title": "گلوگاه مرحله بررسی مالی (تکمیل‌شده)",
            "payload": {"step": "بررسی مالی", "note": "افزایش نیرو پیشنهادی"},
            "reason": "بروزرسانی شواهد تحلیلگر",
        },
    )
    assert ann_edit.status_code == 200
    ann_v2_id = ann_edit.json()["id"]
    assert ann_edit.json()["version_number"] == 2
    assert ann_edit.json()["parent_annotation_id"] == ann_v1_id

    ann_list = client.get(
        f"/api/v1/processes/annotations?domain=process_intel&target_ref_id={imp_pid}",
        headers=admin_headers,
    ).json()
    v1_row = next(a for a in ann_list if a["id"] == ann_v1_id)
    assert v1_row["status"] == "superseded"

    rev = client.post(
        f"/api/v1/processes/annotations/{ann_v2_id}/revert",
        headers=admin_headers,
        json={"reason": "بازگشت تست"},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "reverted"


def test_forms_delete_external_datasource_lookup_acl_and_dashboard_settings(client, admin_headers):
    # 1. Create external SQLite source for lookup_dataset field
    db_path = _make_test_sqlite_db(f"v14_form_{uuid.uuid4().hex[:8]}.sqlite")
    ds_res = client.post(
        "/api/v1/data-sources",
        headers=admin_headers,
        json={
            "name": "External SQLite Form Lookup",
            "source_type": "sqlite",
            "read_only": True,
            "config_json": {"file_path": db_path},
            "credentials": {},
        },
    )
    assert ds_res.status_code == 200
    ext_src_id = ds_res.json()["id"]

    # 2. Create form with external DataSource lookup + all field metadata
    fm_res = client.post(
        "/api/v1/forms",
        headers=admin_headers,
        json={"title": "فرم ثبت شعبه و امتیاز", "slug": f"v14_branch_{uuid.uuid4().hex[:6]}", "description": "تست v1.4"},
    )
    assert fm_res.status_code == 200
    form_id = fm_res.json()["form_id"]

    draft_res = client.put(
        f"/api/v1/forms/{form_id}/draft",
        headers=admin_headers,
        json={
            "fields": [
                {
                    "field_key": "branch",
                    "label": "شعبه",
                    "field_type": "lookup_dataset",
                    "is_required": True,
                    "lookup_config": {
                        "source_type": "data_source",
                        "data_source_id": ext_src_id,
                        "table_name": "lookup_branches",
                        "label_column": "branch_title",
                        "value_column": "branch_code",
                    },
                },
                {
                    "field_key": "rating_score",
                    "label": "امتیاز",
                    "field_type": "rating",
                    "is_required": False,
                },
            ]
        },
    )
    assert draft_res.status_code == 200

    pub_res = client.post(f"/api/v1/forms/{form_id}/publish", headers=admin_headers, json={"changelog": "انتشار تست v1.4"})
    assert pub_res.status_code == 200

    # Verify permissions block on form detail
    det = client.get(f"/api/v1/forms/{form_id}", headers=admin_headers)
    assert det.status_code == 200
    assert det.json()["permissions"]["can_delete"] is True

    # Lookup live options from SQLite DataSource
    lk = client.get(f"/api/v1/forms/{form_id}/lookup/branch", headers=admin_headers)
    assert lk.status_code == 200
    opts = lk.json()
    assert len(opts) == 3
    assert any(o["value"] == "BR-THR" and "تهران" in o["label"] for o in opts)

    # Delete form endpoint
    del_fm = client.delete(f"/api/v1/forms/{form_id}", headers=admin_headers)
    assert del_fm.status_code == 200
    assert client.get(f"/api/v1/forms/{form_id}", headers=admin_headers).status_code == 404

    # 3. Dashboard settings_json persistence for 3-level number formatting
    d_create = client.post(
        "/api/v1/dashboards",
        headers=admin_headers,
        json={"title": "داشبورد تنظیمات عدد v1.4", "description": "تست تنظیم نمایش اعداد"},
    )
    assert d_create.status_code == 200
    dash_id = d_create.json()["id"]

    d_upd = client.put(
        f"/api/v1/dashboards/{dash_id}",
        headers=admin_headers,
        json={"settings_json": {"number_display_mode": "exact"}},
    )
    assert d_upd.status_code == 200
    d_get = client.get(f"/api/v1/dashboards/{dash_id}", headers=admin_headers)
    assert d_get.status_code == 200
    assert d_get.json()["settings"]["number_display_mode"] == "exact"
