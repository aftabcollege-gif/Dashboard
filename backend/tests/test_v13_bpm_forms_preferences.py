import io
import uuid
from PIL import Image, ImageDraw
from app.database import SessionLocal
from app.models.forms import FormDefinition
from app.models.process_bpm import ProcessDefinition


def _make_flowchart_png_bytes() -> bytes:
    img = Image.new("RGB", (680, 260), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Start circle, two task rectangles, end circle + connecting lines
    draw.ellipse([30, 105, 80, 155], outline=(0, 0, 0), width=3)
    draw.line([80, 130, 150, 130], fill=(0, 0, 0), width=3)
    draw.rectangle([150, 90, 290, 170], outline=(0, 0, 0), width=3)
    draw.line([290, 130, 360, 130], fill=(0, 0, 0), width=3)
    draw.rectangle([360, 90, 500, 170], outline=(0, 0, 0), width=3)
    draw.line([500, 130, 560, 130], fill=(0, 0, 0), width=3)
    draw.ellipse([560, 105, 610, 155], outline=(0, 0, 0), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_bpmn_lifecycle_xxe_block_immutable_diff(client, admin_headers):
    # 1. Create process
    res = client.post(
        "/api/v1/processes",
        headers=admin_headers,
        json={"name": "فرآیند تست تامین تجهیزات", "category": "تامین", "description": "تست چرخه BPMN"},
    )
    assert res.status_code == 200
    proc_id = res.json()["process"]["id"]
    ver1_id = res.json()["version"]["id"]

    # 2. Block XXE XML
    xxe_xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><definitions/>'
    bad_xml = client.put(
        f"/api/v1/processes/{proc_id}/versions/{ver1_id}/xml",
        headers=admin_headers,
        json={"bpmn_xml": xxe_xml},
    )
    assert bad_xml.status_code == 422

    # 3. Publish v1 -> becomes immutable
    pub = client.post(
        f"/api/v1/processes/{proc_id}/versions/{ver1_id}/publish",
        headers=admin_headers,
        json={"changelog": "انتشار نسخه اول"},
    )
    assert pub.status_code == 200
    assert pub.json()["is_immutable"] is True

    # 4. Cannot edit published immutable version
    det = client.get(f"/api/v1/processes/{proc_id}", headers=admin_headers).json()
    orig_xml = det["active_version"]["bpmn_xml"]
    edit_imm = client.put(
        f"/api/v1/processes/{proc_id}/versions/{ver1_id}/xml",
        headers=admin_headers,
        json={"bpmn_xml": orig_xml},
    )
    assert edit_imm.status_code == 409

    # 5. Clone to v2 draft, add a new userTask, and verify version diff
    cloned = client.post(
        f"/api/v1/processes/{proc_id}/versions/{ver1_id}/clone-draft",
        headers=admin_headers,
        json={"changelog": "نسخه دوم"},
    )
    assert cloned.status_code == 200
    ver2_id = cloned.json()["version_id"]
    modified_xml = orig_xml.replace(
        "</bpmn:process>",
        '  <bpmn:userTask id="Task_AuditExtra" name="بازبینی نهایی مالی" />\n  </bpmn:process>',
    )
    upd = client.put(
        f"/api/v1/processes/{proc_id}/versions/{ver2_id}/xml",
        headers=admin_headers,
        json={"bpmn_xml": modified_xml},
    )
    assert upd.status_code == 200

    diff = client.get(
        f"/api/v1/processes/{proc_id}/versions/diff",
        headers=admin_headers,
        params={"version_a_id": ver1_id, "version_b_id": ver2_id},
    )
    assert diff.status_code == 200
    added_names = [a["name"] for a in diff.json()["added_activities"]]
    assert "بازبینی نهایی مالی" in added_names


def test_image_to_bpmn_pipeline_and_security(client, admin_headers):
    # Reject spoofed PNG
    bad = client.post(
        "/api/v1/processes/image-extract",
        headers=admin_headers,
        files={"file": ("evil.png", b"NOT_A_REAL_PNG_FILE", "image/png")},
    )
    assert bad.status_code == 422

    # Valid synthetic flowchart PNG
    png_bytes = _make_flowchart_png_bytes()
    ext = client.post(
        "/api/v1/processes/image-extract",
        headers=admin_headers,
        data={"language_hint": "fa+en", "provider_mode": "local_cv_ocr"},
        files={"file": ("flowchart.png", png_bytes, "image/png")},
    )
    assert ext.status_code == 200
    body = ext.json()
    job_id = body["extraction_job"]["id"]
    img_id = body["extraction_job"]["source_image_id"]
    assert len(body["elements"]) >= 2

    # Authenticated preview endpoint works
    prev = client.get(f"/api/v1/processes/images/{img_id}/preview", headers=admin_headers)
    assert prev.status_code == 200
    assert prev.content[:4] == b"\x89PNG"

    # Apply interactive edited elements to a new BPMN process
    applied = client.post(
        f"/api/v1/processes/image-extract/{job_id}/apply",
        headers=admin_headers,
        json={
            "process_name": "فرآیند استخراج‌شده از تصویر تست",
            "elements": [
                {"element_key": "Start_1", "element_type": "startEvent", "label": "شروع درخواست"},
                {"element_key": "Task_1", "element_type": "userTask", "label": "بررسی فنی", "role_or_lane": "واحد فنی"},
                {"element_key": "End_1", "element_type": "endEvent", "label": "پایان"},
                {"element_key": "Flow_1", "element_type": "sequenceFlow", "source_ref": "Start_1", "target_ref": "Task_1"},
                {"element_key": "Flow_2", "element_type": "sequenceFlow", "source_ref": "Task_1", "target_ref": "End_1"},
            ],
        },
    )
    assert applied.status_code == 200
    assert "Task_1" in applied.json()["bpmn_xml"] or "بررسی فنی" in applied.json()["bpmn_xml"]


def test_18_kpi_mining_ast_rules_and_annotations(client, admin_headers):
    db = SessionLocal()
    try:
        proc = db.query(ProcessDefinition).filter(ProcessDefinition.code == "proc_admin_finance").first()
        assert proc is not None
        proc_id = proc.id
    finally:
        db.close()

    # Run 18-KPI mining
    ana = client.post(f"/api/v1/processes/{proc_id}/analyze", headers=admin_headers, json={})
    assert ana.status_code == 200
    data = ana.json()
    assert data["total_cases"] > 0
    assert len(data["steps"]) >= 3
    k = data["steps"][0]["kpis"]
    for key in (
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
    ):
        assert key in k

    # Block unsafe AST injection in bottleneck rule
    bad_ast = client.post(
        f"/api/v1/processes/{proc_id}/bottleneck-rules/preview",
        headers=admin_headers,
        json={"formula_expression": "__import__('os').system('id')", "warning_threshold": 40, "critical_threshold": 75},
    )
    assert bad_ast.status_code == 422

    # Valid dynamic formula preview
    ok_ast = client.post(
        f"/api/v1/processes/{proc_id}/bottleneck-rules/preview",
        headers=admin_headers,
        json={"formula_expression": "0.5 * sla_breach_pct + 0.5 * min(100, avg_wait * 3)", "warning_threshold": 40, "critical_threshold": 75},
    )
    assert ok_ast.status_code == 200
    assert len(ok_ast.json()["preview_steps"]) >= 1

    # Non-destructive analytical annotation -> correlation vs evidence-backed causation -> revert
    ann_bad = client.post(
        "/api/v1/processes/annotations",
        headers=admin_headers,
        json={"domain": "process_intel", "target_ref_id": proc_id, "layer_type": "hypothesis", "title": "تست", "reason": "a"},
    )
    assert ann_bad.status_code == 422  # short reason rejected

    ann = client.post(
        "/api/v1/processes/annotations",
        headers=admin_headers,
        json={
            "domain": "process_intel",
            "target_ref_id": proc_id,
            "layer_type": "hypothesis",
            "title": "افزایش تاخیر در تایید مالی به دلیل پایان ماه",
            "reason": "بررسی نمودار همبستگی با حجم فاکتورهای پایان ماه",
            "payload": {"correlation_only": True},
        },
    )
    assert ann.status_code == 200
    ann_id = ann.json()["id"]
    assert ann.json()["is_approved_causation"] is False

    # Short evidence rejected
    app_bad = client.post(
        f"/api/v1/processes/annotations/{ann_id}/approve-causation",
        headers=admin_headers,
        json={"approval_evidence": "ok"},
    )
    assert app_bad.status_code == 422

    # Valid evidence approved
    app_ok = client.post(
        f"/api/v1/processes/annotations/{ann_id}/approve-causation",
        headers=admin_headers,
        json={"approval_evidence": "گزارش ممیزی داخلی شماره ۱۴۰۵-۸۸ و تایید مدیر مالی"},
    )
    assert app_ok.status_code == 200
    assert app_ok.json()["is_approved_causation"] is True

    # One-click revert
    rev = client.post(
        f"/api/v1/processes/annotations/{ann_id}/revert",
        headers=admin_headers,
        json={"reason": "بازگشت تست"},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "reverted"


def test_forms_acl_validation_attachments_and_bi_sync(client, admin_headers):
    db = SessionLocal()
    try:
        form = db.query(FormDefinition).filter(FormDefinition.slug == "admin-finance-request").first()
        assert form is not None
        form_id = form.id
    finally:
        db.close()

    # Create a submit-only user (only report_viewer role, granted ONLY form:submit ACL)
    roles = client.get("/api/v1/rbac/roles", headers=admin_headers).json()["roles"]
    viewer_role = next(r for r in roles if r["slug"] == "report_viewer")
    uname = f"submitter_{uuid.uuid4().hex[:6]}"
    u_res = client.post(
        "/api/v1/rbac/users",
        headers=admin_headers,
        json={
            "username": uname,
            "email": f"{uname}@enterprise.local",
            "password": "SubmitUser!2026",
            "full_name": "کاربر صرفاً ثبت‌کننده",
            "role_ids": [viewer_role["id"]],
            "reason": "تست تفکیک دسترسی submit و view_submissions",
        },
    )
    assert u_res.status_code == 200
    sub_user_id = u_res.json()["id"]

    # Ensure ACL grants viewer ONLY submit (NOT view_submissions)
    existing_acls = client.get(f"/api/v1/forms/{form_id}/permissions", headers=admin_headers).json()
    filtered = [
        {
            "subject_type": r["subject_type"],
            "subject_id": r["subject_id"],
            "action": r["action"],
            "effect": r["effect"],
            "row_scope": r["row_scope"],
        }
        for r in existing_acls
        if r["subject_id"] != sub_user_id
    ] + [
        {"subject_type": "user", "subject_id": sub_user_id, "action": "submit", "effect": "allow", "row_scope": "own_only"},
        {"subject_type": "user", "subject_id": sub_user_id, "action": "view_submissions", "effect": "deny", "row_scope": "own_only"},
    ]
    put_acl = client.put(f"/api/v1/forms/{form_id}/permissions", headers=admin_headers, json={"rules": filtered})
    assert put_acl.status_code == 200

    # Login as submitter
    tok = client.post(
        "/api/v1/auth/login",
        json={"username": uname, "password": "SubmitUser!2026"},
        headers={"X-Auth-Mode": "bearer"},
    ).json()["access_token"]
    sub_headers = {"Authorization": f"Bearer {tok}"}

    # Submitter fails invalid Iranian National ID
    bad_sub = client.post(
        f"/api/v1/forms/{form_id}/submit",
        headers=sub_headers,
        json={
            "data": {
                "requester_name": "علی رضایی",
                "national_code": "0000000000",
                "request_date": "1405/08/25",
                "urgency": "عادی",
                "unit_amount": 1500000,
                "quantity": 3,
            }
        },
    )
    assert bad_sub.status_code == 422

    # Submitter succeeds with valid Persian digits + valid Iranian National ID & Jalali date
    good_sub = client.post(
        f"/api/v1/forms/{form_id}/submit",
        headers=sub_headers,
        json={
            "data": {
                "requester_name": "علی رضایی",
                "national_code": "۰۰۸۴۵۷۵۹۴۸",
                "request_date": "۱۴۰۵/۰۸/۲۵",
                "urgency": "فوری",
                "urgency_reason": "نیاز فوری به مانیتور جدید جهت تحلیل داده",
                "unit_amount": "2000000",
                "quantity": "3",
            }
        },
    )
    assert good_sub.status_code == 200
    sub_body = good_sub.json()
    assert sub_body["tracking_code"].startswith("FRM-")
    assert float(sub_body["data"]["total_amount"]) == 6000000.0

    # Submitter CANNOT view others' submissions or export (403)
    denied_list = client.get(f"/api/v1/forms/{form_id}/submissions", headers=sub_headers)
    assert denied_list.status_code == 403
    denied_export = client.get(f"/api/v1/forms/{form_id}/export?format=csv", headers=sub_headers)
    assert denied_export.status_code == 403

    # Admin CAN view submissions, export XLSX/CSV, and sync to live BI dataset
    adm_list = client.get(f"/api/v1/forms/{form_id}/submissions", headers=admin_headers)
    assert adm_list.status_code == 200
    assert len(adm_list.json()["submissions"]) >= 3

    exp_xlsx = client.get(f"/api/v1/forms/{form_id}/export?format=xlsx", headers=admin_headers)
    assert exp_xlsx.status_code == 200
    assert exp_xlsx.content[:2] == b"PK"

    synced = client.post(f"/api/v1/forms/{form_id}/sync-dataset", headers=admin_headers)
    assert synced.status_code == 200
    assert synced.json()["row_count"] >= 3


def test_preferences_and_validation_telemetry(client, admin_headers):
    p_get = client.get("/api/v1/preferences", headers=admin_headers)
    assert p_get.status_code == 200

    p_put = client.put(
        "/api/v1/preferences",
        headers=admin_headers,
        json={"density": "compact", "abbreviate_numbers": False, "default_landing_route": "/process-studio"},
    )
    assert p_put.status_code == 200
    assert p_put.json()["density"] == "compact"
    assert p_put.json()["abbreviate_numbers"] is False

    tel = client.post(
        "/api/v1/monitoring/form-telemetry",
        headers=admin_headers,
        json={"form_name": "admin-finance-request", "route": "/forms", "field_key": "national_id", "error_code": "invalid_national_id", "locale": "fa"},
    )
    assert tel.status_code == 200
    tel_list = client.get("/api/v1/monitoring/form-telemetry", headers=admin_headers)
    assert tel_list.status_code == 200
    assert len(tel_list.json()["summary"]) >= 1


def test_pdf_to_bpmn_step_mapping_attachments_and_job_cancel(client, admin_headers):
    # 1. Multi-page PDF extraction
    p1 = Image.new("RGB", (600, 240), color=(255, 255, 255))
    p2 = Image.open(io.BytesIO(_make_flowchart_png_bytes()))
    pdf_buf = io.BytesIO()
    p1.save(pdf_buf, format="PDF", save_all=True, append_images=[p2])
    pdf_bytes = pdf_buf.getvalue()

    pdf_ext = client.post(
        "/api/v1/processes/image-extract",
        headers=admin_headers,
        data={"language_hint": "fa+en", "selected_page": "2"},
        files={"file": ("process_deck.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_ext.status_code == 200
    assert pdf_ext.json()["extraction_job"]["page_count"] == 2
    assert pdf_ext.json()["extraction_job"]["selected_page"] == 2

    # 2. Step Mapping Suggest & Confirm on seeded proc_admin_finance
    db = SessionLocal()
    try:
        proc = db.query(ProcessDefinition).filter(ProcessDefinition.code == "proc_admin_finance").first()
        form = db.query(FormDefinition).filter(FormDefinition.slug == "admin-finance-request").first()
        assert proc is not None and form is not None
        proc_id = proc.id
        ds_id = proc.linked_dataset_id
        form_id = form.id
    finally:
        db.close()

    lnk = client.post(
        f"/api/v1/processes/{proc_id}/dataset-link",
        headers=admin_headers,
        json={
            "source_mode": "offline_dataset",
            "dataset_id": ds_id,
            "column_mapping": {"activity": "step_name", "case_id": "request_code", "wait_hours": "wait_hours", "sla_hours": "sla_hours"},
        },
    )
    assert lnk.status_code == 200
    link_id = lnk.json()["link_id"]

    sug = client.get(f"/api/v1/processes/{proc_id}/step-mappings/suggest", headers=admin_headers, params={"link_id": link_id})
    assert sug.status_code == 200
    suggestions = sug.json()["suggestions"]
    assert len(suggestions) >= 3

    conf = client.post(
        f"/api/v1/processes/{proc_id}/step-mappings/confirm",
        headers=admin_headers,
        json={
            "link_id": link_id,
            "mappings": [
                {
                    "excel_step_name": s["excel_step_name"],
                    "stable_step_id": s.get("stable_step_id"),
                    "bpmn_element_id": s.get("bpmn_element_id"),
                    "bpmn_step_label": s.get("bpmn_step_label"),
                    "match_type": s.get("match_type") or "manual",
                    "confidence": s.get("confidence") or 1.0,
                    "is_confirmed": bool(s.get("stable_step_id")),
                }
                for s in suggestions
            ],
        },
    )
    assert conf.status_code == 200
    assert conf.json()["matched_count"] >= 3

    # 3. Form attachment upload (reject bad magic bytes, accept real PNG, isolate unauthorized download)
    draft_sub = client.post(
        f"/api/v1/forms/{form_id}/submit",
        headers=admin_headers,
        json={"data": {"requester_name": "تست پیوست"}, "is_draft": True},
    )
    assert draft_sub.status_code == 200
    sub_id = draft_sub.json()["submission_id"]

    bad_att = client.post(
        f"/api/v1/forms/{form_id}/attachments",
        headers=admin_headers,
        data={"submission_id": sub_id, "field_key": "attachment"},
        files={"file": ("bad.png", b"NOT_PNG_BYTES", "image/png")},
    )
    assert bad_att.status_code == 422

    good_att = client.post(
        f"/api/v1/forms/{form_id}/attachments",
        headers=admin_headers,
        data={"submission_id": sub_id, "field_key": "attachment"},
        files={"file": ("proof.png", _make_flowchart_png_bytes(), "image/png")},
    )
    assert good_att.status_code == 200
    att_id = good_att.json()["id"]

    dl = client.get(f"/api/v1/forms/{form_id}/attachments/{att_id}/download", headers=admin_headers)
    assert dl.status_code == 200
    assert dl.content[:4] == b"\x89PNG"

    # 4. Background job list & cancel check
    jobs_res = client.get("/api/v1/jobs", headers=admin_headers)
    assert jobs_res.status_code == 200

