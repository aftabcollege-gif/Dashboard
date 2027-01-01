from __future__ import annotations

import uuid

from app.database import SessionLocal
from app.engines.warehouse import warehouse
from app.models.data import DataSource, Dataset, DatasetField, SavedQuery
from app.models.dashboard import Dashboard, DashboardPage, Widget, WidgetQuery, Workspace
from app.models.etl import EtlPipeline
from app.models.forms import FormDefinition, FormField, FormSection, FormVersion
from app.models.intelligence import ProcessDatasetMapping
from app.models.performance_eval import PerfEvalConfigVersion


def _login(client, username: str, password: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Auth-Mode": "bearer"},
    )
    assert res.status_code == 200, f"Login failed for {username}: {res.text}"
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_dashboard_viewer_role_strict_isolation(client, admin_headers):
    """dashboard_viewer role can ONLY see/access permitted dashboards and gets 403 on every other module."""
    roles_res = client.get("/api/v1/rbac/roles", headers=admin_headers)
    assert roles_res.status_code == 200
    roles = roles_res.json()["roles"]
    dv_role = next((r for r in roles if r["slug"] == "dashboard_viewer"), None)
    assert dv_role is not None, "dashboard_viewer role must be seeded"

    # Create two isolated dashboards (one allowed, one explicitly denied)
    d_allow = client.post(
        "/api/v1/dashboards",
        json={"title": f"Allowed Viewer Dash {uuid.uuid4().hex[:6]}", "description": "visible"},
        headers=admin_headers,
    )
    assert d_allow.status_code == 200
    allow_id = d_allow.json()["id"]

    d_deny = client.post(
        "/api/v1/dashboards",
        json={"title": f"Denied Viewer Dash {uuid.uuid4().hex[:6]}", "description": "hidden"},
        headers=admin_headers,
    )
    assert d_deny.status_code == 200
    deny_id = d_deny.json()["id"]

    # Create a dedicated dashboard_viewer user
    uname = f"strict_dv_{uuid.uuid4().hex[:6]}"
    u_res = client.post(
        "/api/v1/rbac/users",
        json={
            "username": uname,
            "email": f"{uname}@org.local",
            "password": "ViewerPass!2026",
            "full_name": "Strict Dashboard Viewer",
            "role_ids": [dv_role["id"]],
        },
        headers=admin_headers,
    )
    assert u_res.status_code == 200, u_res.text
    uid = u_res.json()["id"]

    # Explicitly deny the second dashboard (even if public)
    deny_res = client.put(
        "/api/v1/rbac/permissions/matrix/set",
        json={
            "subject_type": "user",
            "subject_id": uid,
            "resource_type": "dashboard",
            "resource_id": deny_id,
            "action": "view",
            "effect": "deny",
        },
        headers=admin_headers,
    )
    assert deny_res.status_code == 200

    dv_headers = _login(client, uname, "ViewerPass!2026")

    # 1. Permitted dashboards list excludes explicitly denied dashboard
    dash_list_res = client.get("/api/v1/dashboards", headers=dv_headers)
    assert dash_list_res.status_code == 200
    listed_ids = {d["id"] for d in dash_list_res.json()}
    assert allow_id in listed_ids
    assert deny_id not in listed_ids

    # 2. Selecting permitted dashboard works; denied dashboard returns 403
    assert client.get(f"/api/v1/dashboards/{allow_id}", headers=dv_headers).status_code == 200
    assert client.get(f"/api/v1/dashboards/{deny_id}", headers=dv_headers).status_code == 403

    # 3. Every non-dashboard module returns 403
    assert client.get("/api/v1/data-sources", headers=dv_headers).status_code == 403
    assert client.get("/api/v1/datasets", headers=dv_headers).status_code == 403
    assert client.get("/api/v1/forms", headers=dv_headers).status_code == 403
    assert client.get("/api/v1/performance-evaluation/scope", headers=dv_headers).status_code == 403
    assert client.get("/api/v1/rbac/users", headers=dv_headers).status_code == 403
    assert client.get(f"/api/v1/exports/dashboards/{allow_id}/csv", headers=dv_headers).status_code == 403

    # Cleanup
    client.delete(f"/api/v1/dashboards/{allow_id}", headers=admin_headers)
    client.delete(f"/api/v1/dashboards/{deny_id}", headers=admin_headers)
    client.delete(f"/api/v1/rbac/users/{uid}", headers=admin_headers)


def test_perf_eval_dataset_import_and_attach(client, admin_headers):
    """Users can upload/import a CSV directly inside Performance Evaluation or attach an existing dataset."""
    csv_payload = (
        "process_name,request_code,step_name,entered_at,assignee_name,office_name,deputy_name,wait_hours,sla_hours,status\n"
        "فرایند آزمایشی,REQ-1001,ثبت درخواست,2026-01-10T09:00:00,زهرا محمدی,اداره اول,معاونت اول,2.5,8,خاتمه یافته\n"
        "فرایند آزمایشی,REQ-1001,تایید نهایی,2026-01-10T11:30:00,رضا کریمی,اداره اول,معاونت اول,4.0,8,خاتمه یافته\n"
        "فرایند آزمایشی,REQ-1002,ثبت درخواست,2026-01-11T10:00:00,زهرا محمدی,اداره اول,معاونت اول,10.0,8,درگردش\n"
    ).encode("utf-8")

    ds_name = f"PerfUpload_{uuid.uuid4().hex[:6]}"
    imp_res = client.post(
        "/api/v1/performance-evaluation/datasets/import",
        files={"file": ("perf_sample.csv", csv_payload, "text/csv")},
        data={"dataset_name": ds_name, "has_header": "true"},
        headers=admin_headers,
    )
    assert imp_res.status_code == 200, imp_res.text
    imp_data = imp_res.json()
    new_ds_id = imp_data["dataset_id"]

    # Appears in GET /performance-evaluation/datasets and filter-options
    ds_list_res = client.get("/api/v1/performance-evaluation/datasets", headers=admin_headers)
    assert ds_list_res.status_code == 200
    avail_ids = {d["id"] for d in ds_list_res.json()["available_datasets"]}
    assert new_ds_id in avail_ids

    fo_res = client.post(
        "/api/v1/performance-evaluation/filter-options",
        json={"dataset_id": new_ds_id},
        headers=admin_headers,
    )
    assert fo_res.status_code == 200
    assert fo_res.json()["dataset"]["id"] == new_ds_id
    assert "زهرا محمدی" in fo_res.json()["options"]["assignees"]

    # Attach an unrelated dataset too
    all_ds = client.get("/api/v1/datasets", headers=admin_headers).json()
    other_ds = next((d for d in all_ds if d["id"] != new_ds_id and d["id"] not in avail_ids), None)
    if other_ds:
        att_res = client.post(
            "/api/v1/performance-evaluation/datasets/attach",
            json={"dataset_id": other_ds["id"]},
            headers=admin_headers,
        )
        assert att_res.status_code == 200

    # Clean up uploaded dataset
    del_res = client.delete(f"/api/v1/datasets/{new_ds_id}", headers=admin_headers)
    assert del_res.status_code == 200


def test_delete_source_dashboards_and_full_cross_module_purge(client, admin_headers):
    """
    Verifies:
    1. GET /data-sources and /dependencies surface linked datasets and dashboards.
    2. DELETE /data-sources/{id}/dashboards removes only the source's dashboards while keeping source + dataset.
    3. DELETE /data-sources/{id} completely purges source, datasets, DuckDB tables, exclusive dashboards,
       shared dashboard widgets, ETL pipelines, process mappings, perf configs, saved queries, and form lookups.
    """
    me_res = client.get("/api/v1/auth/me", headers=admin_headers)
    assert me_res.status_code == 200
    org_id = me_res.json()["organization_id"]
    uid = me_res.json()["id"]

    # Seed an isolated source + dataset + DuckDB table + dependent artifacts across modules
    suffix = uuid.uuid4().hex[:6]
    table_name = f"wh_purge_test_{suffix}"
    warehouse.execute_raw(f'CREATE TABLE "{table_name}" (id INTEGER, label VARCHAR, amount DOUBLE)')
    warehouse.execute_raw(f"INSERT INTO \"{table_name}\" VALUES (1, 'A', 100.0), (2, 'B', 250.0)")

    with SessionLocal() as db:
        other_ds = db.query(Dataset).filter(Dataset.organization_id == org_id).first()
        assert other_ds is not None
        ws = db.query(Workspace).filter(Workspace.organization_id == org_id).first()
        assert ws is not None

        src = DataSource(
            organization_id=org_id,
            name=f"PurgeSource_{suffix}",
            source_type="csv",
            config_json={},
            health_status="healthy",
        )
        db.add(src)
        db.flush()

        ds = Dataset(
            organization_id=org_id,
            data_source_id=src.id,
            name=f"PurgeDataset_{suffix}",
            warehouse_table=table_name,
            row_count=2,
            profile_json={"perf_eval_enabled": True},
        )
        db.add(ds)
        db.flush()

        db.add(
            DatasetField(
                dataset_id=ds.id,
                field_name="label",
                display_name="Label",
                data_type="string",
                semantic_role="dimension",
            )
        )
        db.add(
            DatasetField(
                dataset_id=ds.id,
                field_name="amount",
                display_name="Amount",
                data_type="float",
                semantic_role="measure",
            )
        )

        # Dashboard 1: exclusively tied to `ds` (for /dashboards delete test)
        dash_one = Dashboard(workspace_id=ws.id, title=f"ExclusiveDash1_{suffix}", created_by=uid)
        db.add(dash_one)
        db.flush()
        p1 = DashboardPage(dashboard_id=dash_one.id, title="Page 1", page_order=0)
        db.add(p1)
        db.flush()
        w1 = Widget(
            dashboard_id=dash_one.id,
            page_id=p1.id,
            dataset_id=ds.id,
            title="Purge Widget 1",
            chart_type="bar",
            layout_x=0,
            layout_y=0,
            layout_w=6,
            layout_h=4,
        )
        db.add(w1)
        db.flush()
        db.add(
            WidgetQuery(
                widget_id=w1.id,
                dataset_id=ds.id,
                query_mode="visual",
                visual_spec_json={"x_field": "label", "y_field": "amount", "aggregation": "SUM"},
            )
        )

        # Dashboard 2: exclusive to `ds` (survives step 1 if we only delete dash_one, then purged in step 2)
        dash_two = Dashboard(workspace_id=ws.id, title=f"ExclusiveDash2_{suffix}", created_by=uid)
        db.add(dash_two)
        db.flush()
        p2 = DashboardPage(dashboard_id=dash_two.id, title="Page 1", page_order=0)
        db.add(p2)
        db.flush()
        w2 = Widget(
            dashboard_id=dash_two.id,
            page_id=p2.id,
            dataset_id=ds.id,
            title="Purge Widget 2",
            chart_type="kpi",
            layout_x=0,
            layout_y=0,
            layout_w=4,
            layout_h=3,
        )
        db.add(w2)
        db.flush()
        db.add(
            WidgetQuery(
                widget_id=w2.id,
                dataset_id=ds.id,
                query_mode="visual",
                visual_spec_json={"y_field": "amount", "aggregation": "SUM"},
            )
        )

        # Dashboard 3: shared dashboard containing one widget from `ds` and one from `other_ds`
        dash_shared = Dashboard(workspace_id=ws.id, title=f"SharedDash_{suffix}", created_by=uid)
        db.add(dash_shared)
        db.flush()
        ps = DashboardPage(dashboard_id=dash_shared.id, title="Main", page_order=0)
        db.add(ps)
        db.flush()
        w_shared_victim = Widget(
            dashboard_id=dash_shared.id,
            page_id=ps.id,
            dataset_id=ds.id,
            title="Victim Shared Widget",
            chart_type="bar",
            layout_x=0,
            layout_y=0,
            layout_w=6,
            layout_h=4,
        )
        w_shared_keeper = Widget(
            dashboard_id=dash_shared.id,
            page_id=ps.id,
            dataset_id=other_ds.id,
            title="Keeper Shared Widget",
            chart_type="bar",
            layout_x=6,
            layout_y=0,
            layout_w=6,
            layout_h=4,
        )
        db.add_all([w_shared_victim, w_shared_keeper])

        # Cross-module bindings: ETL, Process mapping, PerfEval config, SavedQuery, FormDefinition lookup
        etl = EtlPipeline(
            organization_id=org_id,
            name=f"ETL_{suffix}",
            data_source_id=src.id,
            target_dataset_id=ds.id,
            source_query=f"SELECT * FROM {table_name}",
        )
        proc_map = ProcessDatasetMapping(
            organization_id=org_id,
            dataset_id=ds.id,
            mapping_json={"case_id": "id", "activity": "label"},
        )
        perf_cfg = PerfEvalConfigVersion(
            organization_id=org_id,
            dataset_id=ds.id,
            version_number=1,
            is_active=True,
            weights_json={"sla": 100},
            thresholds_json={},
            field_mapping_json={"case_id": "id"},
        )
        sq = SavedQuery(
            organization_id=org_id,
            dataset_id=ds.id,
            name=f"SavedQ_{suffix}",
            query_mode="sql",
            sql_text=f"SELECT * FROM {table_name}",
            created_by=uid,
        )
        form = FormDefinition(
            organization_id=org_id,
            title=f"FormLookup_{suffix}",
            slug=f"form_lookup_{suffix}",
            linked_dataset_id=ds.id,
            created_by=uid,
        )
        db.add_all([etl, proc_map, perf_cfg, sq, form])
        db.flush()

        fv = FormVersion(
            organization_id=org_id,
            form_id=form.id,
            version_number=1,
            status="draft",
            created_by=uid,
        )
        db.add(fv)
        db.flush()

        sec = FormSection(
            organization_id=org_id,
            form_version_id=fv.id,
            section_key="sec_1",
            title="Sec 1",
            order_index=0,
        )
        db.add(sec)
        db.flush()
        fld = FormField(
            organization_id=org_id,
            form_version_id=fv.id,
            section_id=sec.id,
            field_key="lookup_ref",
            label="Lookup Ref",
            field_type="lookup_dataset",
            lookup_config_json={"dataset_id": ds.id, "data_source_id": src.id, "label_column": "label"},
        )
        db.add(fld)
        db.commit()

        src_id = src.id
        ds_id = ds.id
        dash1_id = dash_one.id
        dash2_id = dash_two.id
        dash_shared_id = dash_shared.id
        victim_w_id = w_shared_victim.id
        keeper_w_id = w_shared_keeper.id
        form_id = form.id
        fld_id = fld.id
        sq_id = sq.id

    # Step 1: Verify dependencies appear on GET /data-sources and /dependencies
    deps_res = client.get(f"/api/v1/data-sources/{src_id}/dependencies", headers=admin_headers)
    assert deps_res.status_code == 200
    deps = deps_res.json()
    assert deps["dataset_count"] == 1
    assert deps["dashboard_count"] == 3
    assert deps["etl_pipeline_count"] == 1
    assert deps["linked_form_count"] == 1

    # Step 2: Delete just `dash1_id` via dedicated source-dashboard endpoint
    del_d1 = client.delete(
        f"/api/v1/data-sources/{src_id}/dashboards?dashboard_id={dash1_id}",
        headers=admin_headers,
    )
    assert del_d1.status_code == 200
    assert del_d1.json()["deleted_dashboards"] == 1
    assert client.get(f"/api/v1/dashboards/{dash1_id}", headers=admin_headers).status_code == 404
    # Source & dataset still exist
    assert client.get(f"/api/v1/datasets/{ds_id}/preview", headers=admin_headers).status_code == 200

    # Step 3: Full cascade purge of the DataSource
    purge_res = client.delete(f"/api/v1/data-sources/{src_id}", headers=admin_headers)
    assert purge_res.status_code == 200, purge_res.text
    p_json = purge_res.json()
    assert p_json["deleted_datasets"] == 1
    assert p_json["deleted_dashboards"] >= 1  # dash_two deleted
    assert p_json["deleted_widgets"] >= 1  # w_shared_victim cleaned from shared dashboard

    # Verify all traces across DB & DuckDB are purged
    assert client.get(f"/api/v1/dashboards/{dash2_id}", headers=admin_headers).status_code == 404
    # Shared dashboard survives with only its keeper widget!
    shared_get = client.get(f"/api/v1/dashboards/{dash_shared_id}", headers=admin_headers)
    assert shared_get.status_code == 200
    remaining_w_ids = {w["id"] for w in shared_get.json()["widgets"]}
    assert victim_w_id not in remaining_w_ids
    assert keeper_w_id in remaining_w_ids

    with SessionLocal() as db:
        assert db.query(DataSource).filter(DataSource.id == src_id).first() is None
        assert db.query(Dataset).filter(Dataset.id == ds_id).first() is None
        assert db.query(EtlPipeline).filter(EtlPipeline.data_source_id == src_id).first() is None
        assert db.query(ProcessDatasetMapping).filter(ProcessDatasetMapping.dataset_id == ds_id).first() is None
        assert db.query(PerfEvalConfigVersion).filter(PerfEvalConfigVersion.dataset_id == ds_id).first() is None
        assert db.query(SavedQuery).filter(SavedQuery.id == sq_id).first() is None
        # Form definition & field lookup scrubbed cleanly
        scrubbed_form = db.query(FormDefinition).filter(FormDefinition.id == form_id).first()
        assert scrubbed_form is not None
        assert scrubbed_form.linked_dataset_id is None
        scrubbed_field = db.query(FormField).filter(FormField.id == fld_id).first()
        assert scrubbed_field is not None
        assert "dataset_id" not in (scrubbed_field.lookup_config_json or {})
        assert "data_source_id" not in (scrubbed_field.lookup_config_json or {})

    # DuckDB table dropped
    assert not warehouse.table_exists(table_name)

    # Clean up remaining test dashboard/form
    client.delete(f"/api/v1/dashboards/{dash_shared_id}", headers=admin_headers)
    client.delete(f"/api/v1/forms/{form_id}", headers=admin_headers)
