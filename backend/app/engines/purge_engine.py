"""Deep cascading purge engine for Data Sources, Datasets, Dashboards, and all cross-module references."""

from __future__ import annotations

import os
import re
from typing import Any, Optional

from sqlalchemy import false, or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.core.cache import cache_manager
from app.engines.warehouse import warehouse
from app.models.dashboard import (
    Dashboard,
    DashboardComment,
    DashboardFilter,
    DashboardLayout,
    DashboardPage,
    DashboardState,
    DashboardVersion,
    NamedDashboardLayout,
    Widget,
    WidgetConfig,
    WidgetDrillRule,
    WidgetFilter,
    WidgetQuery,
)
from app.models.data import (
    CompositeDataset,
    DataLineage,
    DataSource,
    DataSourceCredential,
    DataTransformation,
    Dataset,
    DatasetField,
    DatasetRelationship,
    QueryParameter,
    SavedQuery,
    SemanticMetric,
)
from app.models.etl import (
    EtlCheckpoint,
    EtlError,
    EtlJob,
    EtlJobRun,
    EtlMetric,
    EtlPipeline,
    EtlPipelineStep,
    EtlSchedule,
    ScheduledReport,
)
from app.models.forms import FormDefinition, FormField, FormVersion
from app.models.identity import AccessPolicy, ResourcePermission
from app.models.intelligence import (
    ActionItem,
    BpmnBottleneckRule,
    BpmnLayoutConfig,
    ProcessCorrectiveAction,
    ProcessDatasetMapping,
    SecurityDataSourceConnection,
)
from app.models.org_chart import OrgChartAssignment, OrgChartSource, OrgChartUnit
from app.models.performance import (
    CacheMetadata,
    DashboardPerformanceLog,
    MaterializedViewMetadata,
    QueryExecutionLog,
    WidgetPerformanceLog,
)
from app.models.performance_eval import (
    PerfEvalAlertRule,
    PerfEvalAppeal,
    PerfEvalConfigVersion,
    PerfEvalSavedPreset,
)
from app.models.process_bpm import (
    AnalyticalAnnotationLayer,
    ProcessActivityMapping,
    ProcessAnalysisSnapshot,
    ProcessBottleneckResult,
    ProcessDatasetLink,
    ProcessDefinition,
    ProcessDeviation,
    ProcessImprovementSuggestion,
    ProcessMappingReview,
)


def _either_col(col_a, vals_a: list[str], col_b, vals_b: list[str]):
    clauses = []
    if vals_a:
        clauses.append(col_a.in_(vals_a))
    if vals_b:
        clauses.append(col_b.in_(vals_b))
    return or_(*clauses) if clauses else false()


def _safe_remove_org_file(org_id: str, fpath: Optional[str]) -> bool:
    if not fpath or not os.path.exists(fpath):
        return False
    safe_org = re.sub(r"[^A-Za-z0-9_-]", "", org_id) or "default"
    org_dir = os.path.realpath(os.path.join(settings.UPLOADS_DIR, safe_org))
    try:
        real_f = os.path.realpath(fpath)
        if real_f.startswith(org_dir + os.sep) or real_f.startswith(os.path.realpath(settings.UPLOADS_DIR) + os.sep):
            os.remove(real_f)
            return True
    except OSError:
        return False
    return False


def _collect_source_dataset_ids(db: Session, org_id: str, source_id: str) -> list[str]:
    ds_ids: set[str] = set()
    for (did,) in db.query(Dataset.id).filter(
        Dataset.organization_id == org_id,
        Dataset.data_source_id == source_id,
    ).all():
        ds_ids.add(did)

    for (did,) in db.query(CompositeDataset.dataset_id).filter(
        CompositeDataset.organization_id == org_id,
        CompositeDataset.data_source_id == source_id,
        CompositeDataset.dataset_id.isnot(None),
    ).all():
        if did:
            ds_ids.add(did)

    for (did,) in db.query(EtlPipeline.target_dataset_id).filter(
        EtlPipeline.organization_id == org_id,
        EtlPipeline.data_source_id == source_id,
        EtlPipeline.target_dataset_id.isnot(None),
    ).all():
        if did:
            # Include if target dataset belongs to same org and isn't owned by a *different* live data source
            owner_ds = db.query(Dataset).filter(Dataset.id == did, Dataset.organization_id == org_id).first()
            if owner_ds and (not owner_ds.data_source_id or owner_ds.data_source_id == source_id):
                ds_ids.add(did)

    return sorted(ds_ids)


def _collect_referencing_dashboards(
    db: Session,
    org_id: str,
    ds_ids: list[str],
) -> list[dict[str, Any]]:
    if not ds_ids:
        return []

    # Widgets whose dataset_id or WidgetQuery.dataset_id references ds_ids
    w_by_ds = {
        wid: did
        for wid, did in db.query(Widget.id, Widget.dashboard_id)
        .filter(Widget.dataset_id.in_(ds_ids))
        .all()
    }
    wq_wids = [
        wid
        for (wid,) in db.query(WidgetQuery.widget_id)
        .filter(WidgetQuery.dataset_id.in_(ds_ids))
        .all()
    ]
    if wq_wids:
        for wid, did in db.query(Widget.id, Widget.dashboard_id).filter(Widget.id.in_(wq_wids)).all():
            w_by_ds[wid] = did

    f_dash_ids = {
        did
        for (did,) in db.query(DashboardFilter.dashboard_id)
        .filter(DashboardFilter.dataset_id.in_(ds_ids))
        .all()
    }

    candidate_dash_ids = sorted(set(w_by_ds.values()) | f_dash_ids)
    if not candidate_dash_ids:
        return []

    dashboards = (
        db.query(Dashboard)
        .filter(Dashboard.id.in_(candidate_dash_ids))
        .all()
    )
    results: list[dict[str, Any]] = []
    for d in dashboards:
        all_widgets = db.query(Widget.id, Widget.dataset_id).filter(Widget.dashboard_id == d.id).all()
        total_w = len(all_widgets)
        matched_w = sum(1 for wid, wds in all_widgets if wid in w_by_ds or (wds and wds in ds_ids))
        results.append({
            "id": d.id,
            "title": d.title,
            "is_public": bool(d.is_public),
            "widget_count_from_source": matched_w,
            "total_widget_count": total_w,
            "exclusive": total_w == 0 or matched_w >= total_w,
        })
    return results


def inspect_data_source_dependencies(
    db: Session,
    org_id: str,
    source_id: str,
) -> dict[str, Any]:
    ds_ids = _collect_source_dataset_ids(db, org_id, source_id)
    datasets = (
        db.query(Dataset)
        .filter(Dataset.organization_id == org_id, Dataset.id.in_(ds_ids))
        .all()
        if ds_ids
        else []
    )
    dashboards = _collect_referencing_dashboards(db, org_id, ds_ids)
    etl_count = db.query(EtlPipeline).filter(
        EtlPipeline.organization_id == org_id,
        _either_col(EtlPipeline.data_source_id, [source_id], EtlPipeline.target_dataset_id, ds_ids),
    ).count()
    saved_queries_count = (
        db.query(SavedQuery)
        .filter(SavedQuery.organization_id == org_id, SavedQuery.dataset_id.in_(ds_ids))
        .count()
        if ds_ids
        else 0
    )
    forms_def_ids = {
        fid
        for (fid,) in db.query(FormDefinition.id)
        .filter(FormDefinition.organization_id == org_id, FormDefinition.linked_dataset_id.in_(ds_ids))
        .all()
    } if ds_ids else set()
    if ds_ids or source_id:
        fvs = db.query(FormVersion.id, FormVersion.form_id).filter(FormVersion.organization_id == org_id).all()
        fv_to_form = {r[0]: r[1] for r in fvs}
        if fv_to_form:
            for fld in db.query(FormField).filter(FormField.form_version_id.in_(list(fv_to_form.keys()))).all():
                lcfg = fld.lookup_config_json or {}
                if lcfg.get("dataset_id") in ds_ids or lcfg.get("data_source_id") == source_id:
                    forms_def_ids.add(fv_to_form[fld.form_version_id])
    forms_count = len(forms_def_ids)
    perf_configs_count = (
        db.query(PerfEvalConfigVersion)
        .filter(PerfEvalConfigVersion.organization_id == org_id, PerfEvalConfigVersion.dataset_id.in_(ds_ids))
        .count()
        if ds_ids
        else 0
    )
    org_chart_sources_count = db.query(OrgChartSource).filter(
        OrgChartSource.organization_id == org_id,
        _either_col(OrgChartSource.data_source_id, [source_id], OrgChartSource.dataset_id, ds_ids),
    ).count()
    process_links_count = db.query(ProcessDatasetLink).filter(
        ProcessDatasetLink.organization_id == org_id,
        _either_col(ProcessDatasetLink.data_source_id, [source_id], ProcessDatasetLink.dataset_id, ds_ids),
    ).count()

    return {
        "source_id": source_id,
        "datasets": [
            {
                "id": d.id,
                "name": d.name,
                "warehouse_table": d.warehouse_table,
                "row_count": int(d.row_count or 0),
            }
            for d in datasets
        ],
        "dashboards": dashboards,
        "dataset_count": len(datasets),
        "dashboard_count": len(dashboards),
        "etl_pipeline_count": etl_count,
        "etl_pipelines_count": etl_count,
        "saved_queries_count": saved_queries_count,
        "linked_form_count": forms_count,
        "forms_count": forms_count,
        "perf_configs_count": perf_configs_count,
        "org_chart_sources_count": org_chart_sources_count,
        "process_links_count": process_links_count,
    }


def _delete_dashboard_records(db: Session, org_id: str, dashboard_ids: list[str]) -> int:
    if not dashboard_ids:
        return 0

    widget_ids = [
        wid for (wid,) in db.query(Widget.id).filter(Widget.dashboard_id.in_(dashboard_ids)).all()
    ]
    page_ids = [
        pid for (pid,) in db.query(DashboardPage.id).filter(DashboardPage.dashboard_id.in_(dashboard_ids)).all()
    ]

    if widget_ids:
        db.query(WidgetFilter).filter(WidgetFilter.widget_id.in_(widget_ids)).delete(synchronize_session=False)
        db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id.in_(widget_ids)).delete(synchronize_session=False)
        db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(widget_ids)).delete(synchronize_session=False)
        db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(widget_ids)).delete(synchronize_session=False)
        db.query(ResourcePermission).filter(
            ResourcePermission.organization_id == org_id,
            ResourcePermission.resource_type == "widget",
            ResourcePermission.resource_id.in_(widget_ids),
        ).delete(synchronize_session=False)
        db.query(Widget).filter(Widget.id.in_(widget_ids)).delete(synchronize_session=False)

    if page_ids:
        db.query(DashboardLayout).filter(DashboardLayout.page_id.in_(page_ids)).delete(synchronize_session=False)
        db.query(ResourcePermission).filter(
            ResourcePermission.organization_id == org_id,
            ResourcePermission.resource_type == "dashboard_page",
            ResourcePermission.resource_id.in_(page_ids),
        ).delete(synchronize_session=False)

    db.query(DashboardFilter).filter(DashboardFilter.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(DashboardPage).filter(DashboardPage.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(DashboardVersion).filter(DashboardVersion.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(DashboardComment).filter(DashboardComment.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(DashboardState).filter(DashboardState.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(NamedDashboardLayout).filter(NamedDashboardLayout.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(ScheduledReport).filter(
        ScheduledReport.organization_id == org_id,
        ScheduledReport.dashboard_id.in_(dashboard_ids),
    ).delete(synchronize_session=False)
    db.query(DashboardPerformanceLog).filter(DashboardPerformanceLog.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(WidgetPerformanceLog).filter(WidgetPerformanceLog.dashboard_id.in_(dashboard_ids)).delete(synchronize_session=False)
    db.query(AnalyticalAnnotationLayer).filter(
        AnalyticalAnnotationLayer.organization_id == org_id,
        AnalyticalAnnotationLayer.target_ref_id.in_(dashboard_ids + widget_ids),
    ).delete(synchronize_session=False)
    db.query(ActionItem).filter(
        ActionItem.organization_id == org_id,
        ActionItem.source_ref.in_(dashboard_ids + widget_ids),
    ).delete(synchronize_session=False)
    db.query(ResourcePermission).filter(
        ResourcePermission.organization_id == org_id,
        ResourcePermission.resource_type == "dashboard",
        ResourcePermission.resource_id.in_(dashboard_ids),
    ).delete(synchronize_session=False)

    deleted = db.query(Dashboard).filter(Dashboard.id.in_(dashboard_ids)).delete(synchronize_session=False)
    for did in dashboard_ids:
        cache_manager.invalidate_dashboard(did)
    return int(deleted or 0)


def delete_dashboards_for_data_source(
    db: Session,
    org_id: str,
    source_id: str,
    *,
    dashboard_ids: Optional[list[str]] = None,
) -> dict[str, Any]:
    ds_ids = _collect_source_dataset_ids(db, org_id, source_id)
    referencing = _collect_referencing_dashboards(db, org_id, ds_ids)
    allowed_ids = {d["id"] for d in referencing}
    if dashboard_ids:
        target_ids = [did for did in dashboard_ids if did in allowed_ids]
    else:
        target_ids = sorted(allowed_ids)

    deleted_titles = [d["title"] for d in referencing if d["id"] in set(target_ids)]
    deleted_count = _delete_dashboard_records(db, org_id, target_ids)
    cache_manager.invalidate_org(org_id)
    db.commit()
    return {
        "status": "deleted",
        "source_id": source_id,
        "deleted_dashboards": deleted_count,
        "deleted_dashboards_count": deleted_count,
        "deleted_dashboard_ids": target_ids,
        "deleted_dashboard_titles": deleted_titles,
    }


def _cleanup_dataset_dependencies(
    db: Session,
    org_id: str,
    ds_ids: list[str],
    *,
    source_ids: Optional[list[str]] = None,
    delete_dashboards: bool = True,
    delete_all_referencing_dashboards: bool = False,
) -> dict[str, Any]:
    """Removes every cross-module reference to the specified datasets (and optional data sources)."""
    source_ids = source_ids or []
    summary: dict[str, Any] = {
        "deleted_dashboards": 0,
        "deleted_widgets": 0,
        "deleted_datasets": 0,
        "dropped_tables": [],
        "cleaned_forms": 0,
        "cleaned_etl_pipelines": 0,
        "cleaned_queries": 0,
        "cleaned_perf_eval_configs": 0,
        "cleaned_org_chart_sources": 0,
    }

    # 1) Dashboards & Widgets
    referencing_dashboards = _collect_referencing_dashboards(db, org_id, ds_ids)
    if delete_dashboards and referencing_dashboards:
        to_delete_dash_ids = [
            d["id"]
            for d in referencing_dashboards
            if delete_all_referencing_dashboards or d["exclusive"]
        ]
        summary["deleted_dashboards"] = _delete_dashboard_records(db, org_id, to_delete_dash_ids)

    if ds_ids:
        # Clean remaining widgets / widget_queries / dashboard_filters in any multi-source dashboards
        rem_w_ids = {
            wid
            for (wid,) in db.query(Widget.id).filter(Widget.dataset_id.in_(ds_ids)).all()
        }
        rem_w_ids.update(
            wid
            for (wid,) in db.query(WidgetQuery.widget_id).filter(WidgetQuery.dataset_id.in_(ds_ids)).all()
        )
        rem_w_list = sorted(rem_w_ids)
        if rem_w_list:
            db.query(WidgetFilter).filter(WidgetFilter.widget_id.in_(rem_w_list)).delete(synchronize_session=False)
            db.query(WidgetDrillRule).filter(WidgetDrillRule.widget_id.in_(rem_w_list)).delete(synchronize_session=False)
            db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(rem_w_list)).delete(synchronize_session=False)
            db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(rem_w_list)).delete(synchronize_session=False)
            db.query(ResourcePermission).filter(
                ResourcePermission.organization_id == org_id,
                ResourcePermission.resource_type == "widget",
                ResourcePermission.resource_id.in_(rem_w_list),
            ).delete(synchronize_session=False)
            summary["deleted_widgets"] = int(
                db.query(Widget).filter(Widget.id.in_(rem_w_list)).delete(synchronize_session=False) or 0
            )

        db.query(DashboardFilter).filter(DashboardFilter.dataset_id.in_(ds_ids)).delete(synchronize_session=False)

    # 2) Warehouse Tables & Materialized Views (DuckDB + metadata)
    ds_rows = (
        db.query(Dataset).filter(Dataset.organization_id == org_id, Dataset.id.in_(ds_ids)).all()
        if ds_ids
        else []
    )
    for ds in ds_rows:
        if ds.warehouse_table:
            other_ref = (
                db.query(Dataset)
                .filter(Dataset.warehouse_table == ds.warehouse_table, Dataset.id.notin_(ds_ids))
                .first()
            )
            if not other_ref:
                try:
                    warehouse.drop_table(ds.warehouse_table)
                    summary["dropped_tables"].append(ds.warehouse_table)
                except Exception:
                    pass
        # Drop any dynamic perf/pi materialized views associated with this dataset
        mv_rows = db.query(MaterializedViewMetadata).filter(MaterializedViewMetadata.dataset_id == ds.id).all()
        for mv in mv_rows:
            if mv.view_name:
                try:
                    warehouse.drop_table(mv.view_name)
                    summary["dropped_tables"].append(mv.view_name)
                except Exception:
                    pass
        db.query(MaterializedViewMetadata).filter(MaterializedViewMetadata.dataset_id == ds.id).delete(synchronize_session=False)

    # Best-effort cleanup of orphan mv_perf_* or mv_pi_* DuckDB tables matching ds prefixes
    if ds_ids:
        try:
            existing_tbls = [
                r.get("name") or list(r.values())[0]
                for r in warehouse.execute_query("SHOW TABLES", limit=5000).get("rows", [])
            ]
            short_prefixes = {re.sub(r"[^a-z0-9]", "", d.lower())[:12] for d in ds_ids}
            for tbl in existing_tbls:
                if not isinstance(tbl, str):
                    continue
                if any(
                    (tbl.startswith("mv_perf_") or tbl.startswith("mv_pi_") or tbl.startswith("stg1_mv_perf_"))
                    and p and p in tbl.lower()
                    for p in short_prefixes
                ):
                    try:
                        warehouse.drop_table(tbl)
                        summary["dropped_tables"].append(tbl)
                    except Exception:
                        pass
        except Exception:
            pass

    # 3) Datasets, Semantic Layer, Relationships, Saved Queries, Lineage, Policies
    if ds_ids:
        sq_ids = [
            qid
            for (qid,) in db.query(SavedQuery.id)
            .filter(SavedQuery.organization_id == org_id, SavedQuery.dataset_id.in_(ds_ids))
            .all()
        ]
        if sq_ids:
            db.query(WidgetQuery).filter(WidgetQuery.saved_query_id.in_(sq_ids)).update(
                {WidgetQuery.saved_query_id: None}, synchronize_session=False
            )
            db.query(QueryParameter).filter(QueryParameter.query_id.in_(sq_ids)).delete(synchronize_session=False)
            summary["cleaned_queries"] = int(
                db.query(SavedQuery).filter(SavedQuery.id.in_(sq_ids)).delete(synchronize_session=False) or 0
            )
        db.query(DatasetField).filter(DatasetField.dataset_id.in_(ds_ids)).delete(synchronize_session=False)
        db.query(DataTransformation).filter(DataTransformation.dataset_id.in_(ds_ids)).delete(synchronize_session=False)
        db.query(SemanticMetric).filter(SemanticMetric.dataset_id.in_(ds_ids)).delete(synchronize_session=False)
        db.query(DatasetRelationship).filter(
            (DatasetRelationship.left_dataset_id.in_(ds_ids))
            | (DatasetRelationship.right_dataset_id.in_(ds_ids))
        ).delete(synchronize_session=False)
        db.query(DataLineage).filter(
            ((DataLineage.source_type == "dataset") & (DataLineage.source_id.in_(ds_ids)))
            | ((DataLineage.target_type == "dataset") & (DataLineage.target_id.in_(ds_ids)))
        ).delete(synchronize_session=False)
        db.query(AccessPolicy).filter(
            AccessPolicy.organization_id == org_id,
            AccessPolicy.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(CacheMetadata).filter(
            CacheMetadata.organization_id == org_id,
            CacheMetadata.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(QueryExecutionLog).filter(
            QueryExecutionLog.organization_id == org_id,
            QueryExecutionLog.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(ResourcePermission).filter(
            ResourcePermission.organization_id == org_id,
            ResourcePermission.resource_type == "dataset",
            ResourcePermission.resource_id.in_(ds_ids),
        ).delete(synchronize_session=False)

    # 4) Composite Datasets & ETL Pipelines
    if source_ids or ds_ids:
        db.query(CompositeDataset).filter(
            CompositeDataset.organization_id == org_id,
            _either_col(CompositeDataset.data_source_id, source_ids, CompositeDataset.dataset_id, ds_ids),
        ).delete(synchronize_session=False)

        pipe_ids = [
            pid
            for (pid,) in db.query(EtlPipeline.id).filter(
                EtlPipeline.organization_id == org_id,
                _either_col(EtlPipeline.data_source_id, source_ids, EtlPipeline.target_dataset_id, ds_ids),
            ).all()
        ]
        if pipe_ids:
            db.query(EtlCheckpoint).filter(EtlCheckpoint.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlError).filter(EtlError.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlMetric).filter(EtlMetric.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlJobRun).filter(EtlJobRun.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlJob).filter(EtlJob.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlSchedule).filter(EtlSchedule.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            db.query(EtlPipelineStep).filter(EtlPipelineStep.pipeline_id.in_(pipe_ids)).delete(synchronize_session=False)
            summary["cleaned_etl_pipelines"] = int(
                db.query(EtlPipeline).filter(EtlPipeline.id.in_(pipe_ids)).delete(synchronize_session=False) or 0
            )

    # 5) Form Builder & Dynamic Forms (unlink dataset & scrub lookup_dataset field configs)
    if source_ids or ds_ids:
        forms = db.query(FormDefinition).filter(FormDefinition.organization_id == org_id).all()
        for fm in forms:
            touched = False
            if fm.linked_dataset_id and fm.linked_dataset_id in ds_ids:
                fm.linked_dataset_id = None
                touched = True
            sj = dict(fm.settings_json or {})
            if sj.get("dataset_id") in ds_ids or sj.get("data_source_id") in source_ids:
                sj.pop("dataset_id", None)
                sj.pop("data_source_id", None)
                sj.pop("warehouse_table", None)
                fm.settings_json = sj
                flag_modified(fm, "settings_json")
                touched = True
            if touched:
                summary["cleaned_forms"] += 1

        # Clean FormField lookup_dataset references across all form versions in the org
        fvs = db.query(FormVersion.id).filter(FormVersion.organization_id == org_id).all()
        fv_ids = [r[0] for r in fvs]
        if fv_ids:
            fields = db.query(FormField).filter(FormField.form_version_id.in_(fv_ids)).all()
            for fld in fields:
                cfg = dict(fld.lookup_config_json or {})
                changed = False
                if cfg.get("dataset_id") in ds_ids:
                    cfg.pop("dataset_id", None)
                    cfg.pop("label_column", None)
                    cfg.pop("value_column", None)
                    changed = True
                if cfg.get("data_source_id") in source_ids:
                    cfg.pop("data_source_id", None)
                    cfg.pop("table_name", None)
                    cfg.pop("label_column", None)
                    cfg.pop("value_column", None)
                    changed = True
                if changed:
                    fld.lookup_config_json = cfg
                    flag_modified(fld, "lookup_config_json")

    # 6) Process Intelligence, BPMN Studio, Security Log Sources
    if ds_ids:
        db.query(ProcessDatasetMapping).filter(
            ProcessDatasetMapping.organization_id == org_id,
            ProcessDatasetMapping.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(ProcessCorrectiveAction).filter(
            ProcessCorrectiveAction.organization_id == org_id,
            ProcessCorrectiveAction.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(BpmnBottleneckRule).filter(
            BpmnBottleneckRule.organization_id == org_id,
            BpmnBottleneckRule.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        for blc in db.query(BpmnLayoutConfig).filter(BpmnLayoutConfig.organization_id == org_id).all():
            sk = blc.scope_key or ""
            if any(did in sk for did in ds_ids):
                db.delete(blc)
        db.query(AnalyticalAnnotationLayer).filter(
            AnalyticalAnnotationLayer.organization_id == org_id,
            AnalyticalAnnotationLayer.target_ref_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(ActionItem).filter(
            ActionItem.organization_id == org_id,
            ActionItem.source_ref.in_(ds_ids),
        ).delete(synchronize_session=False)

        # Unlink ProcessDefinition & cleanup snapshots / dataset links
        for pdef in db.query(ProcessDefinition).filter(
            ProcessDefinition.organization_id == org_id,
            ProcessDefinition.linked_dataset_id.in_(ds_ids),
        ).all():
            pdef.linked_dataset_id = None

        snap_ids = [
            sid
            for (sid,) in db.query(ProcessAnalysisSnapshot.id).filter(
                ProcessAnalysisSnapshot.organization_id == org_id,
                ProcessAnalysisSnapshot.dataset_id.in_(ds_ids),
            ).all()
        ]
        if snap_ids:
            db.query(ProcessBottleneckResult).filter(ProcessBottleneckResult.snapshot_id.in_(snap_ids)).delete(synchronize_session=False)
            db.query(ProcessDeviation).filter(ProcessDeviation.snapshot_id.in_(snap_ids)).delete(synchronize_session=False)
            db.query(ProcessImprovementSuggestion).filter(ProcessImprovementSuggestion.snapshot_id.in_(snap_ids)).delete(synchronize_session=False)
            db.query(ProcessAnalysisSnapshot).filter(ProcessAnalysisSnapshot.id.in_(snap_ids)).delete(synchronize_session=False)

    if source_ids or ds_ids:
        link_ids = [
            lid
            for (lid,) in db.query(ProcessDatasetLink.id).filter(
                ProcessDatasetLink.organization_id == org_id,
                _either_col(ProcessDatasetLink.data_source_id, source_ids, ProcessDatasetLink.dataset_id, ds_ids),
            ).all()
        ]
        if link_ids:
            db.query(ProcessActivityMapping).filter(ProcessActivityMapping.link_id.in_(link_ids)).delete(synchronize_session=False)
            db.query(ProcessMappingReview).filter(ProcessMappingReview.link_id.in_(link_ids)).delete(synchronize_session=False)
            db.query(ProcessDatasetLink).filter(ProcessDatasetLink.id.in_(link_ids)).delete(synchronize_session=False)

        db.query(SecurityDataSourceConnection).filter(
            SecurityDataSourceConnection.organization_id == org_id,
            _either_col(SecurityDataSourceConnection.data_source_id, source_ids, SecurityDataSourceConnection.dataset_id, ds_ids),
        ).delete(synchronize_session=False)

    # 7) Performance Evaluation configs, alert rules, appeals, and saved presets
    if ds_ids:
        summary["cleaned_perf_eval_configs"] = int(
            db.query(PerfEvalConfigVersion).filter(
                PerfEvalConfigVersion.organization_id == org_id,
                PerfEvalConfigVersion.dataset_id.in_(ds_ids),
            ).delete(synchronize_session=False) or 0
        )
        db.query(PerfEvalAlertRule).filter(
            PerfEvalAlertRule.organization_id == org_id,
            PerfEvalAlertRule.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        db.query(PerfEvalAppeal).filter(
            PerfEvalAppeal.organization_id == org_id,
            PerfEvalAppeal.dataset_id.in_(ds_ids),
        ).delete(synchronize_session=False)
        for preset in db.query(PerfEvalSavedPreset).filter(PerfEvalSavedPreset.organization_id == org_id).all():
            cj = dict(preset.config_json or {})
            fl = dict(cj.get("filters") or {})
            if fl.get("dataset_id") in ds_ids:
                fl.pop("dataset_id", None)
                cj["filters"] = fl
                preset.config_json = cj
                flag_modified(preset, "config_json")

    # 8) Dynamic Org-Chart Sources & Units synced exclusively from deleted source(s)
    if source_ids or ds_ids:
        oc_sources = db.query(OrgChartSource).filter(
            OrgChartSource.organization_id == org_id,
            _either_col(OrgChartSource.data_source_id, source_ids, OrgChartSource.dataset_id, ds_ids),
        ).all()
        oc_source_ids = [ocs.id for ocs in oc_sources]
        if oc_source_ids:
            unit_ids = [
                uid
                for (uid,) in db.query(OrgChartUnit.id).filter(
                    OrgChartUnit.organization_id == org_id,
                    OrgChartUnit.source_id.in_(oc_source_ids),
                ).all()
            ]
            if unit_ids:
                db.query(OrgChartAssignment).filter(
                    OrgChartAssignment.organization_id == org_id,
                    OrgChartAssignment.unit_id.in_(unit_ids),
                ).delete(synchronize_session=False)
                db.query(OrgChartUnit).filter(OrgChartUnit.id.in_(unit_ids)).delete(synchronize_session=False)
            summary["cleaned_org_chart_sources"] = int(
                db.query(OrgChartSource).filter(OrgChartSource.id.in_(oc_source_ids)).delete(synchronize_session=False) or 0
            )

    # 9) Finally remove Datasets themselves
    if ds_ids:
        summary["deleted_datasets"] = int(
            db.query(Dataset).filter(Dataset.organization_id == org_id, Dataset.id.in_(ds_ids)).delete(synchronize_session=False) or 0
        )
        for did in ds_ids:
            cache_manager.invalidate_dataset(did)

    return summary


def purge_dataset_completely(
    db: Session,
    org_id: str,
    dataset_id: str,
    *,
    delete_dashboards: bool = False,
) -> dict[str, Any]:
    ds = db.query(Dataset).filter(Dataset.id == dataset_id, Dataset.organization_id == org_id).first()
    if not ds:
        raise ValueError("Dataset not found")

    if ds.data_source_id:
        src = db.query(DataSource).filter(DataSource.id == ds.data_source_id).first()
        other_ds = (
            db.query(Dataset)
            .filter(Dataset.data_source_id == ds.data_source_id, Dataset.id != ds.id)
            .first()
        )
        if src and not other_ds and src.source_type in (
            "excel", "csv", "tsv", "json", "jsonl", "ndjson", "log", "txt", "xml"
        ):
            _safe_remove_org_file(org_id, (src.config_json or {}).get("file_path"))

    summary = _cleanup_dataset_dependencies(
        db,
        org_id,
        [ds.id],
        source_ids=[],
        delete_dashboards=delete_dashboards,
    )
    cache_manager.invalidate_org(org_id)
    db.commit()
    return {"status": "deleted", **summary}


def purge_data_source_completely(
    db: Session,
    org_id: str,
    source_id: str,
    *,
    delete_dashboards: bool = True,
    delete_all_referencing_dashboards: bool = False,
) -> dict[str, Any]:
    src = db.query(DataSource).filter(DataSource.id == source_id, DataSource.organization_id == org_id).first()
    if not src:
        raise ValueError("Data source not found")

    ds_ids = _collect_source_dataset_ids(db, org_id, src.id)
    _safe_remove_org_file(org_id, (src.config_json or {}).get("file_path"))

    summary = _cleanup_dataset_dependencies(
        db,
        org_id,
        ds_ids,
        source_ids=[src.id],
        delete_dashboards=delete_dashboards,
        delete_all_referencing_dashboards=delete_all_referencing_dashboards,
    )

    db.query(DataSourceCredential).filter(DataSourceCredential.data_source_id == src.id).delete(synchronize_session=False)
    db.query(DataLineage).filter(
        ((DataLineage.source_type == "data_source") & (DataLineage.source_id == src.id))
        | ((DataLineage.target_type == "data_source") & (DataLineage.target_id == src.id))
    ).delete(synchronize_session=False)
    db.query(ResourcePermission).filter(
        ResourcePermission.organization_id == org_id,
        ResourcePermission.resource_type == "data_source",
        ResourcePermission.resource_id == src.id,
    ).delete(synchronize_session=False)

    db.delete(src)
    cache_manager.invalidate_org(org_id)
    db.commit()
    return {"status": "deleted", "source_id": source_id, "removed_dataset_ids": ds_ids, **summary}
