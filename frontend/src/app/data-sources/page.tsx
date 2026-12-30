"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  LayoutDashboard,
  Play,
  Plus,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
  XCircle,
} from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import { IntelligentDashboardStudio } from "@/components/ai/IntelligentDashboardStudio";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { hasAnyPermission, hasPermission } from "@/lib/permissions";

export default function DataSourcesPage() {
  const { user, locale, showToast, dataRevision, bumpDataRevision } = useBi();
  const isFa = locale === "fa";
  const [sources, setSources] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [supported, setSupported] = useState<{ databases: string[]; files: string[]; capabilities?: Record<string, any> }>({ databases: [], files: [], capabilities: {} });
  const [materializeBusy, setMaterializeBusy] = useState<string | null>(null);
  const canEditSources = hasPermission(user, "data_source", "edit");
  const canDeleteSources = hasAnyPermission(user, [
    ["data_source", "delete"],
    ["data_source", "edit"],
  ]);
  const canDeleteDashboards = hasPermission(user, "dashboard", "delete");
  const [lastImported, setLastImported] = useState<any>(null);
  const [studioDatasetId, setStudioDatasetId] = useState<string>("");

  // Source dashboard management & full purge modals
  const [dashDeleteTarget, setDashDeleteTarget] = useState<any>(null);
  const [dashDeps, setDashDeps] = useState<any>(null);
  const [selectedDashIds, setSelectedDashIds] = useState<string[]>([]);
  const [dashDeleteBusy, setDashDeleteBusy] = useState(false);

  const [purgeTarget, setPurgeTarget] = useState<any>(null);
  const [purgeDeps, setPurgeDeps] = useState<any>(null);
  const [purgeDeleteDashboards, setPurgeDeleteDashboards] = useState(true);
  const [purgeDeleteAllReferencing, setPurgeDeleteAllReferencing] = useState(false);
  const [purgeBusy, setPurgeBusy] = useState(false);

  // New DB Connector form
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState("postgresql");
  const [host, setHost] = useState("localhost");
  const [port, setPort] = useState("5432");
  const [database, setDatabase] = useState("");
  const [filePath, setFilePath] = useState("");
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [readOnly, setReadOnly] = useState(true);

  // Schema browser + live query
  const [selectedSchema, setSelectedSchema] = useState<any>(null);
  const [directQuerySql, setDirectQuerySql] = useState("SELECT * FROM erp_orders LIMIT 10");
  const [directQueryRes, setDirectQueryRes] = useState<any>(null);

  // File Drag & Drop Importer
  const [fileObj, setFileObj] = useState<File | null>(null);
  const [datasetName, setDatasetName] = useState("");
  const [sheetName, setSheetName] = useState("");
  const [selectedSheets, setSelectedSheets] = useState<string[]>([]);
  const [mergeSheets, setMergeSheets] = useState(false);
  const [selectedColumns, setSelectedColumns] = useState<string[]>([]);
  const [asyncImport, setAsyncImport] = useState(true);
  const [activeJob, setActiveJob] = useState<any>(null);
  const [hasHeader, setHasHeader] = useState(true);
  const [nullStrategy, setNullStrategy] = useState("keep");
  const [deduplicate, setDeduplicate] = useState(false);
  const [previewData, setPreviewData] = useState<any>(null);
  const [previewColPage, setPreviewColPage] = useState(0);
  const [previewing, setPreviewing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [colRenames, setColRenames] = useState<Record<string, string>>({});
  const [typeOverrides, setTypeOverrides] = useState<Record<string, string>>({});
  const [dragging, setDragging] = useState(false);

  // Shared Composite Dataset Builder
  const [compositeList, setCompositeList] = useState<any[]>([]);
  const [compName, setCompName] = useState("");
  const [compBaseTable, setCompBaseTable] = useState("");
  const [compJoinTable, setCompJoinTable] = useState("");
  const [compJoinType, setCompJoinType] = useState("LEFT");
  const [compLeftCol, setCompLeftCol] = useState("");
  const [compRightCol, setCompRightCol] = useState("");
  const [compSchedule, setCompSchedule] = useState("manual");
  const [compBusy, setCompBusy] = useState(false);

  const load = () => {
    apiFetch("/data-sources").then(setSources).catch((err: any) => showToast(err?.message || "خطا در بارگذاری منابع داده"));
    apiFetch("/datasets").then(setDatasets).catch(() => {});
    apiFetch("/data-sources/supported-types").then(setSupported).catch(() => {});
    apiFetch("/data-sources/composite-datasets").then(setCompositeList).catch(() => {});
  };

  const canViewSources = hasPermission(user, "data_source", "view");

  useEffect(() => {
    if (user && canViewSources) load();
  }, [user, canViewSources, dataRevision]);

  const clearClientArtifactsAfterPurge = (purgedSourceId: string, removedDatasetIds: string[] = [], removedTableNames: string[] = []) => {
    if (selectedSchema?.source_id === purgedSourceId) {
      setSelectedSchema(null);
      setDirectQueryRes(null);
    }
    if (lastImported && removedDatasetIds.includes(lastImported.dataset_id)) {
      setLastImported(null);
    }
    if (studioDatasetId && removedDatasetIds.includes(studioDatasetId)) {
      setStudioDatasetId("");
    }
    if (removedTableNames.includes(compBaseTable)) setCompBaseTable("");
    if (removedTableNames.includes(compJoinTable)) setCompJoinTable("");
    if (typeof window !== "undefined") {
      try {
        // Clear any per-source / per-dataset browser caches
        Object.keys(localStorage).forEach((k) => {
          if (removedDatasetIds.some((did) => k.includes(did)) || k.includes(purgedSourceId)) {
            localStorage.removeItem(k);
          }
        });
        window.dispatchEvent(
          new CustomEvent("bi:datasource-purged", {
            detail: { sourceId: purgedSourceId, datasetIds: removedDatasetIds },
          })
        );
      } catch {
        // ignore storage restrictions
      }
    }
    bumpDataRevision();
    load();
  };

  const openDashboardsModal = async (source: any) => {
    setDashDeleteTarget(source);
    setDashDeps(null);
    setSelectedDashIds([]);
    try {
      const deps = await apiFetch<any>(`/data-sources/${source.id}/dependencies`);
      setDashDeps(deps);
      const list = deps?.dashboards || [];
      setSelectedDashIds(list.map((d: any) => d.id));
    } catch (err: any) {
      setDashDeps({ dashboards: source.linked_dashboards || [] });
      setSelectedDashIds((source.linked_dashboards || []).map((d: any) => d.id));
      if (err?.message) showToast(err.message);
    }
  };

  const handleDeleteSourceDashboards = async (deleteAll: boolean) => {
    if (!dashDeleteTarget) return;
    const targets = deleteAll
      ? (dashDeps?.dashboards || []).map((d: any) => d.id)
      : selectedDashIds;
    if (!targets.length) {
      showToast(isFa ? "هیچ داشبوردی برای حذف انتخاب نشده است." : "No dashboards selected.");
      return;
    }
    setDashDeleteBusy(true);
    try {
      let deletedCount = 0;
      if (deleteAll || targets.length === (dashDeps?.dashboards || []).length) {
        const res: any = await apiFetch(`/data-sources/${dashDeleteTarget.id}/dashboards`, {
          method: "DELETE",
        });
        deletedCount = res?.deleted_dashboards || targets.length;
      } else {
        for (const dashId of targets) {
          const res: any = await apiFetch(
            `/data-sources/${dashDeleteTarget.id}/dashboards?dashboard_id=${encodeURIComponent(dashId)}`,
            { method: "DELETE" }
          );
          deletedCount += res?.deleted_dashboards || 1;
        }
      }
      showToast(
        isFa
          ? `${deletedCount} داشبورد مرتبط با منبع «${dashDeleteTarget.name}» حذف شد.`
          : `Deleted ${deletedCount} dashboard(s) linked to "${dashDeleteTarget.name}".`
      );
      setDashDeleteTarget(null);
      setDashDeps(null);
      bumpDataRevision();
      load();
    } catch (err: any) {
      showToast(err?.message || (isFa ? "خطا در حذف داشبوردها" : "Failed to delete dashboards"));
    } finally {
      setDashDeleteBusy(false);
    }
  };

  const openPurgeModal = async (source: any) => {
    setPurgeTarget(source);
    setPurgeDeps(null);
    setPurgeDeleteDashboards(true);
    setPurgeDeleteAllReferencing(false);
    try {
      const deps = await apiFetch<any>(`/data-sources/${source.id}/dependencies`);
      setPurgeDeps(deps);
    } catch {
      setPurgeDeps({
        datasets: source.linked_datasets || [],
        dashboards: source.linked_dashboards || [],
      });
    }
  };

  const handleConfirmPurgeSource = async () => {
    if (!purgeTarget) return;
    setPurgeBusy(true);
    try {
      const tableNames = (purgeDeps?.datasets || []).map((d: any) => d.warehouse_table).filter(Boolean);
      const res: any = await apiFetch(
        `/data-sources/${purgeTarget.id}?delete_dashboards=${purgeDeleteDashboards}&delete_all_referencing_dashboards=${purgeDeleteAllReferencing}`,
        { method: "DELETE" }
      );
      const removedDsIds = (res?.removed_dataset_ids || []) as string[];
      const delDash = res?.deleted_dashboards ?? 0;
      const delDs = res?.deleted_datasets ?? removedDsIds.length;
      showToast(
        isFa
          ? `منبع «${purgeTarget.name}» و آثار آن پاکسازی شد (${delDs} دیتاست، ${delDash} داشبورد حذف و فرم‌ها پاکسازی شدند).`
          : `Purged "${purgeTarget.name}" (${delDs} dataset(s), ${delDash} dashboard(s) removed).`
      );
      const purgedId = purgeTarget.id;
      setPurgeTarget(null);
      setPurgeDeps(null);
      clearClientArtifactsAfterPurge(purgedId, removedDsIds, tableNames);
    } catch (err: any) {
      showToast(err?.message || (isFa ? "خطا در حذف منبع داده" : "Purge failed"));
    } finally {
      setPurgeBusy(false);
    }
  };

  const handleCreateSource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (name.trim().length < 2) {
      showToast(isFa ? "نام منبع داده حداقل ۲ کاراکتر باشد." : "Data source name min 2 chars.");
      return;
    }
    try {
      const cfg: any = {};
      if (sourceType === "sqlite") cfg.file_path = filePath;
      else if (sourceType === "rest_api" || sourceType === "graphql") cfg.url = url;
      else {
        cfg.host = host;
        cfg.port = Number(port);
        cfg.database = database;
      }
      await apiFetch("/data-sources", {
        method: "POST",
        body: JSON.stringify({
          name,
          source_type: sourceType,
          read_only: readOnly,
          config_json: cfg,
          credentials: { username, password },
        }),
      });
      setName("");
      showToast("Data source saved (credentials encrypted)");
      load();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleTest = async (id: string) => {
    try {
      const res = await apiFetch<any>(`/data-sources/${id}/test`, { method: "POST" });
      showToast(res.ok ? `Connected: ${res.message}` : `Failed: ${res.error}`);
      load();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleInspectSchema = async (id: string) => {
    try {
      const res: any = await apiFetch(`/data-sources/${id}/schema`);
      setSelectedSchema(res);
      if (res?.tables?.[0]?.table_name) {
        setCompBaseTable(res.tables[0].table_name);
      }
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleMaterializeTable = async (sourceId: string, tableName: string) => {
    setMaterializeBusy(tableName);
    try {
      const res: any = await apiFetch(`/data-sources/${sourceId}/materialize-dataset`, {
        method: "POST",
        body: JSON.stringify({
          table_name: tableName,
          dataset_name: `${tableName}`,
          max_rows: 250000,
        }),
      });
      showToast(
        isFa
          ? `جدول «${tableName}» با ${res.row_count || 0} ردیف به دیتاست آماده تحلیل تبدیل شد!`
          : `Materialized '${tableName}' (${res.row_count || 0} rows) as dataset`
      );
      load();
    } catch (err: any) {
      showToast(err.message || "خطا در تبدیل جدول به دیتاست");
    } finally {
      setMaterializeBusy(null);
    }
  };

  const handleCreateComposite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSchema || !compName || !compBaseTable) return;
    setCompBusy(true);
    try {
      const joins =
        compJoinTable && compLeftCol && compRightCol
          ? [
              {
                table: compJoinTable,
                join_type: compJoinType,
                left_table: compBaseTable,
                left_col: compLeftCol,
                right_col: compRightCol,
              },
            ]
          : [];
      const res: any = await apiFetch("/data-sources/composite-datasets", {
        method: "POST",
        body: JSON.stringify({
          data_source_id: selectedSchema.source_id,
          name: compName,
          base_table: compBaseTable,
          joins,
          refresh_schedule: compSchedule,
        }),
      });
      setCompName("");
      showToast(
        locale === "fa"
          ? `دیتاست ترکیبی با ${res.total_rows || 0} ردیف ساخته شد`
          : `Composite dataset created (${res.total_rows || 0} rows)`
      );
      load();
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setCompBusy(false);
    }
  };

  const handleRunDirectQuery = async () => {
    if (!selectedSchema) return;
    try {
      const res = await apiFetch(`/data-sources/${selectedSchema.source_id}/query`, {
        method: "POST",
        body: JSON.stringify({ query: directQuerySql, limit: 50 }),
      });
      setDirectQueryRes(res);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handlePreviewFile = async (file: File, chosenSheet?: string) => {
    setFileObj(file);
    setPreviewColPage(0);
    if (!chosenSheet) setDatasetName(file.name.replace(/\.[^.]+$/, ""));
    const fd = new FormData();
    fd.append("file", file);
    if (chosenSheet) fd.append("sheet_name", chosenSheet);
    fd.append("has_header", String(hasHeader));
    fd.append("null_strategy", nullStrategy);
    fd.append("deduplicate", String(deduplicate));
    fd.append("column_renames_json", JSON.stringify(colRenames));
    fd.append("type_overrides_json", JSON.stringify(typeOverrides));

    setPreviewing(true);
    try {
      const res: any = await apiFetch("/data-sources/files/preview", { method: "POST", body: fd });
      setPreviewData(res);
      if (res.sheets?.length && !chosenSheet) {
        setSheetName(res.sheets[0]);
        setSelectedSheets([res.sheets[0]]);
      }
      if (Array.isArray(res.columns)) {
        setSelectedColumns(res.columns.map((c: any) => c.field_name));
      }
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setPreviewing(false);
    }
  };

  const pollBackgroundJob = async (jobId: string) => {
    for (let i = 0; i < 240; i++) {
      await new Promise((r) => setTimeout(r, 700));
      const j: any = await apiFetch(`/jobs/${jobId}`);
      setActiveJob(j);
      if (j.status === "completed") {
        setLastImported(j.result);
        setPreviewData(null);
        setPreviewColPage(0);
        setFileObj(null);
        setColRenames({});
        setTypeOverrides({});
        showToast(
          locale === "fa"
            ? `ورود داده‌ها با ${j.result?.row_count || 0} ردیف تکمیل شد!`
            : `Imported ${j.result?.row_count || 0} rows!`
        );
        load();
        return;
      }
      if (j.status === "failed") {
        showToast(j.error_message || "Background import failed");
        return;
      }
    }
  };

  const handleImportDataset = async () => {
    if (!fileObj || !datasetName || importing) return;
    const fd = new FormData();
    fd.append("file", fileObj);
    fd.append("dataset_name", datasetName);
    if (sheetName) fd.append("sheet_name", sheetName);
    fd.append("sheet_names_json", JSON.stringify(selectedSheets));
    fd.append("merge_sheets", String(mergeSheets));
    fd.append("has_header", String(hasHeader));
    fd.append("null_strategy", nullStrategy);
    fd.append("deduplicate", String(deduplicate));
    fd.append("column_renames_json", JSON.stringify(colRenames));
    fd.append("type_overrides_json", JSON.stringify(typeOverrides));
    fd.append("selected_columns_json", JSON.stringify(selectedColumns));
    fd.append("async_mode", String(asyncImport));
    setImporting(true);
    try {
      const res: any = await apiFetch("/data-sources/files/import", { method: "POST", body: fd });
      if (res.job_id) {
        setActiveJob({ id: res.job_id, status: res.status, progress_pct: 5, stage_label: "شروع پردازش..." });
        await pollBackgroundJob(res.job_id);
      } else {
        showToast(`Imported ${res.row_count} rows into '${res.name || res.warehouse_table}'!`);
        setLastImported(res);
        setPreviewData(null);
        setPreviewColPage(0);
        setFileObj(null);
        setColRenames({});
        setTypeOverrides({});
        load();
      }
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setImporting(false);
    }
  };

  const handleBuildDashboardForDataset = (dsId: string) => {
    setStudioDatasetId(dsId);
  };

  return (
    <AppShell>
      <PermissionGuard resourceType="data_source" action="view" fallbackPath="/dashboards">
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-bold flex items-center gap-2">
            <Database className="w-5 h-5" style={{ color: "var(--bi-primary)" }} /> Data Connectivity & File Ingestion
          </h1>
          <p className="text-xs mt-1" style={{ color: "var(--bi-muted)" }}>
            Connect to PostgreSQL, SQL Server, MySQL, MariaDB, Oracle, SQLite, MongoDB, REST/GraphQL APIs or drag & drop Excel, CSV, TSV, JSON/JSONL, Log (.log/.txt), or XML files (no row/column limits).
          </p>
        </div>

        {/* Section 1: Drag & Drop File Ingestion */}
        <div className="bi-card p-5 space-y-4">
          <h2 className="text-sm font-bold flex items-center gap-2">
            <FileSpreadsheet className="w-4 h-4 text-emerald-500" /> Excel / Log / CSV / JSON File Importer
          </h2>

          <div
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              const f = e.dataTransfer.files?.[0];
              if (f) handlePreviewFile(f);
            }}
            className={`border-2 border-dashed rounded-xl p-6 text-center transition cursor-pointer ${
              dragging ? "bg-blue-500/10 border-blue-500" : ""
            }`}
            style={{ borderColor: dragging ? "var(--bi-primary)" : "var(--bi-border)" }}
          >
            <UploadCloud className="w-8 h-8 mx-auto mb-2 opacity-60" />
            <p className="text-xs font-semibold">
              {locale === "fa"
                ? "فایل اکسل (.xlsx / .xls)، فایل لاگ (.log / .txt / .jsonl) یا CSV/JSON/XML را اینجا بکشید و رها کنید"
                : "Drag & drop .xlsx, .xls, .csv, .tsv, .json, .jsonl, .ndjson, .log, .txt, .xml here or select a file"}
            </p>
            <input
              type="file"
              accept=".xlsx,.xls,.csv,.tsv,.json,.jsonl,.ndjson,.log,.txt,.xml"
              onChange={(e) => e.target.files?.[0] && handlePreviewFile(e.target.files[0])}
              className="mt-3 text-xs"
            />
            {previewing && (
              <p className="text-xs mt-2 text-blue-500 font-semibold">
                {locale === "fa" ? "در حال خواندن و پیش‌نمایش فایل..." : "Reading & generating preview..."}
              </p>
            )}
          </div>

          {activeJob && (
            <div className="p-3.5 rounded-xl border space-y-2 text-xs" style={{ borderColor: "var(--bi-border)", background: "rgba(37,99,235,0.06)" }}>
              <div className="flex items-center justify-between font-bold">
                <span>{activeJob.title || (locale === "fa" ? "پردازش ناهمزمان فایل" : "Async Job")}</span>
                <span className="font-mono text-blue-500">{Math.round(activeJob.progress_pct || 0)}%</span>
              </div>
              <div className="w-full h-2 rounded-full bg-slate-500/20 overflow-hidden">
                <div
                  className="h-full transition-all duration-300"
                  style={{ width: `${Math.max(4, Math.min(100, activeJob.progress_pct || 0))}%`, background: activeJob.status === "failed" ? "#ef4444" : "var(--bi-primary)" }}
                />
              </div>
              <div className="flex items-center justify-between text-[11px] opacity-80">
                <span>{activeJob.stage_label}</span>
                {activeJob.processed_items > 0 && <span>{Number(activeJob.processed_items).toLocaleString()} ردیف پردازش شد</span>}
              </div>
            </div>
          )}

          {lastImported && (
            <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/5 p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400 font-semibold">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>
                  {locale === "fa"
                    ? `فایل «${lastImported.name}» با ${lastImported.row_count} ردیف با موفقیت وارد شد!`
                    : `Dataset "${lastImported.name}" (${lastImported.row_count} rows) imported and ready!`}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleBuildDashboardForDataset(lastImported.dataset_id || lastImported.id)}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-white font-semibold bg-emerald-600 hover:bg-emerald-700"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  {locale === "fa" ? "تحلیل، انتخاب KPIها و ساخت داشبورد" : "Analyze, Confirm KPIs & Build Dashboard"}
                </button>
              </div>
            </div>
          )}

          {studioDatasetId && (
            <IntelligentDashboardStudio
              key={studioDatasetId}
              initialDatasetId={studioDatasetId}
              onClose={() => setStudioDatasetId("")}
            />
          )}

          {datasets.length > 0 && (
            <div className="pt-3 border-t space-y-2" style={{ borderColor: "var(--bi-border)" }}>
              <div className="text-xs font-bold flex items-center justify-between">
                <span>
                  {locale === "fa" ? `مجموعه‌داده‌های آماده (${datasets.length})` : `Available Datasets (${datasets.length})`}
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
                {datasets.map((ds) => (
                  <div
                    key={ds.id}
                    className="p-2.5 rounded-lg border flex items-center justify-between gap-2"
                    style={{ borderColor: "var(--bi-border)", backgroundColor: "var(--bi-surface)" }}
                  >
                    <div className="min-w-0">
                      <div className="font-semibold truncate flex items-center gap-1.5">
                        {ds.name}
                        {ds.is_uploaded_excel && (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 text-[10px]">Excel</span>
                        )}
                      </div>
                      <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                        {(ds.row_count || 0).toLocaleString()} {locale === "fa" ? "ردیف" : "rows"}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleBuildDashboardForDataset(ds.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-violet-600 text-white text-[11px] font-semibold hover:bg-violet-700"
                      >
                        <Sparkles className="w-3 h-3" />
                        {locale === "fa" ? "انتخاب KPI و ساخت داشبورد" : "Confirm KPIs & Build"}
                      </button>
                      {ds.is_uploaded_excel && (
                        <button
                          type="button"
                          onClick={() => apiFetch(`/datasets/${ds.id}`, { method: "DELETE" }).then(load)}
                          className="p-1 text-red-500 hover:bg-red-500/10 rounded"
                          title="Delete uploaded dataset"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {previewData && (() => {
            const PREVIEW_COL_PAGE_SIZE = 40;
            const totalCols = previewData.columns?.length || 0;
            const totalColPages = Math.max(1, Math.ceil(totalCols / PREVIEW_COL_PAGE_SIZE));
            const safeColPage = Math.min(previewColPage, totalColPages - 1);
            const startCol = safeColPage * PREVIEW_COL_PAGE_SIZE;
            const visibleCols = (previewData.columns || []).slice(startCol, startCol + PREVIEW_COL_PAGE_SIZE);
            return (
              <div className="space-y-3 pt-2 border-t text-xs" style={{ borderColor: "var(--bi-border)" }}>
                {/* Row Accounting & Quality Warnings */}
                {previewData.row_accounting && (
                  <div className="p-2.5 rounded-lg border flex flex-wrap items-center justify-between gap-2 text-[11px]" style={{ borderColor: "var(--bi-border)", background: "rgba(16,185,129,0.06)" }}>
                    <div className="flex flex-wrap gap-3">
                      <span>{locale === "fa" ? "ردیف ورودی:" : "Input:"} <b>{(previewData.row_accounting.input_rows || 0).toLocaleString()}</b></span>
                      <span>{locale === "fa" ? "ردیف معتبر:" : "Valid:"} <b className="text-emerald-500">{(previewData.row_accounting.valid_rows || 0).toLocaleString()}</b></span>
                      <span>{locale === "fa" ? "نامعتبر/حذف‌شده:" : "Invalid:"} <b className="text-amber-500">{(previewData.row_accounting.invalid_rows || 0).toLocaleString()}</b></span>
                      <span>{locale === "fa" ? "ستون انتخابی:" : "Selected Cols:"} <b>{selectedColumns.length} / {totalCols}</b></span>
                    </div>
                    {(previewData.row_accounting.warnings || []).length > 0 && (
                      <div className="text-amber-500 font-semibold">{previewData.row_accounting.warnings.join(" · ")}</div>
                    )}
                  </div>
                )}

                {/* Multi-Sheet Selection Bar */}
                {previewData.sheets?.length > 1 && (
                  <div className="p-2.5 rounded-lg border space-y-2" style={{ borderColor: "var(--bi-border)" }}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold">
                        {locale === "fa" ? `انتخاب شیت‌های اکسل (${previewData.sheets.length} شیت):` : `Select Sheets (${previewData.sheets.length}):`}
                      </span>
                      <label className="flex items-center gap-1.5 cursor-pointer font-semibold text-blue-500">
                        <input type="checkbox" checked={mergeSheets} onChange={(e) => setMergeSheets(e.target.checked)} />
                        {locale === "fa" ? "ادغام شیت‌های انتخابی در یک مجموعه داده واحد" : "Merge selected sheets into one Dataset"}
                      </label>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {previewData.sheets.map((s: string) => {
                        const checked = selectedSheets.includes(s);
                        const sum = (previewData.sheet_summaries || []).find((x: any) => x.sheet_name === s);
                        return (
                          <label key={s} className="flex items-center gap-1.5 px-2.5 py-1 rounded border cursor-pointer" style={{ borderColor: checked ? "var(--bi-primary)" : "var(--bi-border)" }}>
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) =>
                                setSelectedSheets((prev) =>
                                  e.target.checked ? [...prev, s] : prev.filter((x) => x !== s)
                                )
                              }
                            />
                            <span>{s}</span>
                            {sum && <span className="opacity-65 text-[10px]">({sum.estimated_rows.toLocaleString()} ردیف)</span>}
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-2 md:grid-cols-6 gap-2 items-center">
                  <input
                    value={datasetName}
                    onChange={(e) => setDatasetName(e.target.value)}
                    placeholder="Dataset Name"
                    className="px-2.5 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                  {previewData.sheets?.length > 0 && (
                    <select
                      value={sheetName}
                      onChange={(e) => { setSheetName(e.target.value); fileObj && handlePreviewFile(fileObj, e.target.value); }}
                      className="px-2.5 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {previewData.sheets.map((s: string) => <option key={s} value={s}>پیش‌نمایش: {s}</option>)}
                    </select>
                  )}
                  <select value={nullStrategy} onChange={(e) => setNullStrategy(e.target.value)} className="px-2.5 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                    <option value="keep">مقادیر خالی: حفظ</option>
                    <option value="drop_rows">مقادیر خالی: حذف سطر</option>
                    <option value="fill_zero">پرکردن با صفر/نامشخص</option>
                    <option value="fill_mean">پرکردن با میانگین</option>
                  </select>
                  <label className="flex items-center gap-1.5 px-2">
                    <input type="checkbox" checked={deduplicate} onChange={(e) => setDeduplicate(e.target.checked)} />
                    <span>حذف تکراری ({previewData.duplicate_count})</span>
                  </label>
                  <label className="flex items-center gap-1.5 px-2">
                    <input type="checkbox" checked={asyncImport} onChange={(e) => setAsyncImport(e.target.checked)} />
                    <span>پردازش پس‌زمینه (%)</span>
                  </label>
                  <button
                    type="button"
                    disabled={importing}
                    onClick={handleImportDataset}
                    className="px-3 py-1.5 rounded text-white font-bold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60"
                  >
                    {importing
                      ? locale === "fa" ? "در حال ورود داده‌ها..." : "Importing..."
                      : `${locale === "fa" ? "ورود" : "Import"} (${previewData.row_count_estimated ? "~" : ""}${(previewData.total_rows || 0).toLocaleString()} ردیف)`}
                  </button>
                </div>

                {totalCols > PREVIEW_COL_PAGE_SIZE && (
                  <div className="flex items-center justify-between px-2 py-1 rounded bg-slate-500/10 text-[11px]">
                    <span>
                      Showing columns {startCol + 1}–{Math.min(startCol + PREVIEW_COL_PAGE_SIZE, totalCols)} of {totalCols.toLocaleString()}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={safeColPage <= 0}
                        onClick={() => setPreviewColPage((p) => Math.max(0, p - 1))}
                        className="px-2 py-0.5 rounded border disabled:opacity-40"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        Prev Cols
                      </button>
                      <button
                        type="button"
                        disabled={safeColPage >= totalColPages - 1}
                        onClick={() => setPreviewColPage((p) => Math.min(totalColPages - 1, p + 1))}
                        className="px-2 py-0.5 rounded border disabled:opacity-40"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        Next Cols
                      </button>
                    </div>
                  </div>
                )}

                <div className="overflow-auto max-h-56 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                        {visibleCols.map((c: any) => (
                          <th key={c.field_name} className="px-2.5 py-2 text-start font-semibold whitespace-nowrap align-top">
                            <div className="space-y-1">
                              <label className="flex items-center gap-1 text-[10px] cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={selectedColumns.includes(c.field_name)}
                                  onChange={(e) =>
                                    setSelectedColumns((prev) =>
                                      e.target.checked
                                        ? [...prev, c.field_name]
                                        : prev.filter((x) => x !== c.field_name)
                                    )
                                  }
                                />
                                <span>{locale === "fa" ? "انتخاب ستون" : "Include"}</span>
                              </label>
                              <input
                                value={colRenames[c.field_name] ?? c.field_name}
                                onChange={(e) => setColRenames({ ...colRenames, [c.field_name]: e.target.value })}
                                className="w-28 px-1.5 py-0.5 rounded border bg-transparent text-[11px] font-semibold"
                                style={{ borderColor: "var(--bi-border)" }}
                                title="Rename column"
                              />
                              <select
                                value={typeOverrides[c.field_name] || ""}
                                onChange={(e) => setTypeOverrides({ ...typeOverrides, [c.field_name]: e.target.value })}
                                className="block w-28 px-1 py-0.5 rounded border bg-transparent text-[10px] opacity-80"
                                style={{ borderColor: "var(--bi-border)" }}
                                title="Cast data type"
                              >
                                <option value="">Auto ({c.data_type})</option>
                                <option value="string">string</option>
                                <option value="integer">integer</option>
                                <option value="float">float</option>
                                <option value="date">date</option>
                                <option value="boolean">boolean</option>
                              </select>
                            </div>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {previewData.preview_rows.slice(0, 15).map((r: any, i: number) => (
                        <tr key={i} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                          {visibleCols.map((c: any) => (
                            <td key={c.field_name} className="px-2.5 py-1 whitespace-nowrap">{String(r[c.field_name] ?? "")}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })()}
        </div>

        {/* Section 2: Database & API Connections */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <form onSubmit={handleCreateSource} className="bi-card p-5 space-y-3 text-xs">
            <h2 className="text-sm font-bold flex items-center gap-1.5"><Plus className="w-4 h-4" /> New Connection</h2>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Connection Name" className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} required />
            <select value={sourceType} onChange={(e) => setSourceType(e.target.value)} className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
              {supported.databases.map((dbType) => <option key={dbType} value={dbType}>{dbType.toUpperCase()}</option>)}
            </select>
            {supported.capabilities?.[sourceType] && (
              <div className="text-[10px] px-2.5 py-1.5 rounded border flex items-center justify-between gap-2" style={{ borderColor: "var(--bi-border)" }}>
                <span>
                  {supported.capabilities[sourceType].full_extraction
                    ? (isFa ? "✅ پشتیبانی کامل کوئری و استخراج اسکیما فعال است" : "✅ Full query & schema introspection ready")
                    : (supported.capabilities[sourceType].note || (isFa ? `⚠️ حالت محدود (${supported.capabilities[sourceType].mode}) — درایور بومی نصب نیست` : `⚠️ Limited mode (${supported.capabilities[sourceType].mode})`))}
                </span>
              </div>
            )}

            {sourceType === "sqlite" ? (
              <input value={filePath} onChange={(e) => setFilePath(e.target.value)} placeholder="/path/to/database.sqlite" className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
            ) : sourceType === "rest_api" || sourceType === "graphql" ? (
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://api.example.com/data" className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
            ) : (
              <>
                <div className="grid grid-cols-3 gap-2">
                  <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="Host" className="col-span-2 px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input value={port} onChange={(e) => setPort(e.target.value)} placeholder="Port" className="px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <input value={database} onChange={(e) => setDatabase(e.target.value)} placeholder="Database / Schema" className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                <div className="grid grid-cols-2 gap-2">
                  <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username" className="px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" className="px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
              </>
            )}

            <label className="flex items-center gap-2">
              <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
              <span>Enforce Read-Only Connection</span>
            </label>
            <button type="submit" className="w-full py-2 rounded-lg text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
              Save Encrypted Connection
            </button>
          </form>

          <div className="lg:col-span-2 bi-card p-5 space-y-3">
            <h2 className="text-sm font-bold">
              {isFa ? `منابع داده پیکربندی‌شده (${sources.length})` : `Configured Data Sources (${sources.length})`}
            </h2>
            <div className="space-y-2.5 text-xs">
              {sources.map((s) => {
                const dsCount = s.dataset_count ?? (s.linked_datasets?.length || 0);
                const dashCount = s.dashboard_count ?? (s.linked_dashboards?.length || 0);
                return (
                  <div
                    key={s.id}
                    className="p-3.5 rounded-lg border flex flex-wrap items-center justify-between gap-2.5"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <div className="space-y-1 min-w-0">
                      <div className="font-bold flex items-center gap-2 flex-wrap">
                        <span>{s.name}</span>
                        <span className="px-2 py-0.5 rounded bg-slate-500/15 text-[10px] uppercase">{s.source_type}</span>
                        {s.read_only && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-500 text-[10px]">
                            READ-ONLY
                          </span>
                        )}
                        {s.driver_capabilities && !s.driver_capabilities.full_extraction && (
                          <span
                            className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-500 text-[10px]"
                            title={s.driver_capabilities.note || ""}
                          >
                            {isFa ? "محدود (TCP-only)" : "TCP-only"}
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] flex flex-wrap items-center gap-2" style={{ color: "var(--bi-muted)" }}>
                        <span className="inline-flex items-center gap-1">
                          {s.health_status === "healthy" ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5 text-amber-500" />
                          )}
                          {isFa ? `وضعیت: ${s.health_status}` : `Status: ${s.health_status}`}
                          {s.last_error ? ` · ${s.last_error}` : ""}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-500 font-semibold text-[10px]">
                          {isFa ? `${dsCount} دیتاست` : `${dsCount} datasets`}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-purple-500/10 text-purple-500 font-semibold text-[10px]">
                          {isFa ? `${dashCount} داشبورد متصل` : `${dashCount} linked dashboards`}
                        </span>
                      </div>
                      {Array.isArray(s.linked_dashboards) && s.linked_dashboards.length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {s.linked_dashboards.map((d: any) => (
                            <Link
                              key={d.id}
                              href={`/dashboards/${d.id}`}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] hover:opacity-80"
                              style={{ borderColor: "var(--bi-border)" }}
                            >
                              <LayoutDashboard className="w-2.5 h-2.5 text-purple-500" />
                              {d.title}
                            </Link>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleTest(s.id)}
                        className="px-2.5 py-1 rounded border hover:opacity-80"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        {isFa ? "تست اتصال" : "Test"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleInspectSchema(s.id)}
                        className="px-2.5 py-1 rounded border hover:opacity-80"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        {isFa ? "اسکیما و کوئری" : "Schema & Query"}
                      </button>
                      {canDeleteDashboards && (
                        <button
                          type="button"
                          data-help-key="ds_delete_dashboards_btn"
                          disabled={dashCount === 0}
                          onClick={() => openDashboardsModal(s)}
                          title={
                            dashCount === 0
                              ? isFa
                                ? "داشبوردی به این منبع متصل نیست"
                                : "No linked dashboards"
                              : isFa
                              ? "حذف داشبورد یا داشبوردهای مرتبط با این منبع"
                              : "Delete dashboards built from this source"
                          }
                          className="px-2.5 py-1 rounded border border-amber-500/50 text-amber-600 dark:text-amber-400 hover:bg-amber-500/10 disabled:opacity-40 inline-flex items-center gap-1 font-semibold"
                        >
                          <LayoutDashboard className="w-3 h-3" />
                          <span>
                            {dashCount <= 1
                              ? isFa
                                ? "حذف داشبورد منبع"
                                : "Delete Dashboard"
                              : isFa
                              ? `حذف داشبوردها (${dashCount})`
                              : `Delete Dashboards (${dashCount})`}
                          </span>
                        </button>
                      )}
                      {canDeleteSources && (
                        <button
                          type="button"
                          data-help-key="ds_delete_source_btn"
                          onClick={() => openPurgeModal(s)}
                          title={
                            isFa
                              ? "حذف کامل منبع داده و پاکسازی تمامی آثار و وابستگی‌ها"
                              : "Purge data source & all dependencies"
                          }
                          className="px-2.5 py-1 rounded bg-rose-600 text-white hover:bg-rose-700 inline-flex items-center gap-1 font-semibold"
                        >
                          <Trash2 className="w-3 h-3" />
                          <span>{isFa ? "حذف منبع" : "Delete Source"}</span>
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Schema Inspector & Live Query */}
        {selectedSchema && (
          <div className="bi-card p-5 space-y-4 text-xs">
            <h3 className="text-sm font-bold">Schema Explorer & Direct Query</h3>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="space-y-2 max-h-64 overflow-y-auto border rounded p-2.5" style={{ borderColor: "var(--bi-border)" }}>
                {selectedSchema.tables.map((tb: any) => (
                  <div key={tb.table_name} className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-blue-500">{tb.table_name} ({tb.object_type})</span>
                      {canEditSources && (
                        <button
                          type="button"
                          disabled={materializeBusy === tb.table_name}
                          onClick={() => handleMaterializeTable(selectedSchema.source_id, tb.table_name)}
                          className="px-2 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-semibold hover:bg-emerald-700 disabled:opacity-50"
                          title={isFa ? "ساخت دیتاست آماده تحلیل در انبار برای داشبورد، کوئری و BPMN" : "Materialize as Dataset"}
                        >
                          {materializeBusy === tb.table_name ? "..." : (isFa ? "+ تبدیل به دیتاست" : "+ Materialize")}
                        </button>
                      )}
                    </div>
                    <div className="ps-3 text-[11px] opacity-80 space-y-0.5">
                      {tb.columns.map((c: any) => (
                        <div key={c.name}>{c.name} : {c.type} {c.primary_key ? "🔑" : ""}</div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <div className="md:col-span-2 space-y-2">
                <div className="flex gap-2">
                  <input value={directQuerySql} onChange={(e) => setDirectQuerySql(e.target.value)} className="flex-1 px-3 py-2 rounded border font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <button onClick={handleRunDirectQuery} className="px-4 py-2 rounded text-white font-semibold flex items-center gap-1" style={{ background: "var(--bi-primary)" }}>
                    <Play className="w-3.5 h-3.5" /> Run
                  </button>
                </div>
                {directQueryRes && (
                  <div className="overflow-auto max-h-52 border rounded" style={{ borderColor: "var(--bi-border)" }}>
                    <table className="w-full text-[11px]">
                      <thead>
                        <tr className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                          {directQueryRes.columns.map((c: string) => <th key={c} className="px-2 py-1 text-start">{c}</th>)}
                        </tr>
                      </thead>
                      <tbody>
                        {directQueryRes.rows.slice(0, 20).map((r: any, idx: number) => (
                          <tr key={idx} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                            {directQueryRes.columns.map((c: string) => <td key={c} className="px-2 py-1">{String(r[c] ?? "")}</td>)}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* Shared Composite Multi-Table Dataset Builder */}
                <form onSubmit={handleCreateComposite} className="p-3 rounded-xl border space-y-2.5 mt-3" style={{ borderColor: "var(--bi-border)", background: "rgba(16,185,129,0.04)" }}>
                  <div className="font-bold text-xs text-emerald-500">
                    {locale === "fa"
                      ? "ساخت مجموعه داده ترکیبی مشترک (Composite Dataset + Join چندجدولی برای استفاده در BPMN و داشبوردها)"
                      : "Build Shared Multi-Table Joined Dataset"}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <input
                      value={compName}
                      onChange={(e) => setCompName(e.target.value)}
                      placeholder={locale === "fa" ? "نام مجموعه داده جدید" : "Composite Dataset Name"}
                      className="px-2.5 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                      required
                    />
                    <select
                      value={compBaseTable}
                      onChange={(e) => setCompBaseTable(e.target.value)}
                      className="px-2.5 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {(selectedSchema.tables || []).map((tb: any) => (
                        <option key={tb.table_name} value={tb.table_name}>جدول اصلی: {tb.table_name}</option>
                      ))}
                    </select>
                    <select
                      value={compSchedule}
                      onChange={(e) => setCompSchedule(e.target.value)}
                      className="px-2.5 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="manual">{locale === "fa" ? "به‌روزرسانی دستی" : "Manual Refresh"}</option>
                      <option value="hourly">{locale === "fa" ? "به‌روزرسانی ساعتی" : "Hourly"}</option>
                      <option value="daily">{locale === "fa" ? "به‌روزرسانی روزانه" : "Daily"}</option>
                      <option value="weekly">{locale === "fa" ? "به‌روزرسانی هفتگی" : "Weekly"}</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    <select
                      value={compJoinTable}
                      onChange={(e) => setCompJoinTable(e.target.value)}
                      className="px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="">{locale === "fa" ? "بدون Join (تک‌جدول)" : "No Join (Single Table)"}</option>
                      {(selectedSchema.tables || []).filter((tb: any) => tb.table_name !== compBaseTable).map((tb: any) => (
                        <option key={tb.table_name} value={tb.table_name}>Join با: {tb.table_name}</option>
                      ))}
                    </select>
                    <select
                      value={compJoinType}
                      onChange={(e) => setCompJoinType(e.target.value)}
                      className="px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="LEFT">LEFT JOIN</option>
                      <option value="INNER">INNER JOIN</option>
                      <option value="RIGHT">RIGHT JOIN</option>
                    </select>
                    <input
                      value={compLeftCol}
                      onChange={(e) => setCompLeftCol(e.target.value)}
                      placeholder={locale === "fa" ? "کلید جدول اصلی" : "Left Key Col"}
                      className="px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                    <input
                      value={compRightCol}
                      onChange={(e) => setCompRightCol(e.target.value)}
                      placeholder={locale === "fa" ? "کلید جدول دوم" : "Right Key Col"}
                      className="px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={compBusy}
                    className="px-4 py-1.5 rounded text-white font-semibold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50"
                  >
                    {compBusy ? "..." : locale === "fa" ? "ایجاد و بارگذاری در انبار مشترک" : "Build & Materialize Dataset"}
                  </button>
                </form>
              </div>
            </div>
          </div>
        )}

        {/* Composite Datasets Registry */}
        {compositeList.length > 0 && (
          <div className="bi-card p-5 space-y-3 text-xs">
            <h2 className="text-sm font-bold">
              {locale === "fa" ? `دیتاست‌های ترکیبی مشترک (${compositeList.length})` : `Shared Composite Datasets (${compositeList.length})`}
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {compositeList.map((c) => (
                <div key={c.id} className="p-3 rounded-lg border flex items-center justify-between gap-2" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="min-w-0">
                    <div className="font-bold truncate">{c.name}</div>
                    <div className="text-[11px] opacity-75">
                      {c.refresh_schedule} · {c.last_status} {c.last_refreshed_at ? `· ${new Date(c.last_refreshed_at).toLocaleString(locale === "fa" ? "fa-IR" : "en-US")}` : ""}
                    </div>
                    {c.last_error && <div className="text-[10px] text-red-500 truncate">{c.last_error}</div>}
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() =>
                        apiFetch(`/data-sources/composite-datasets/${c.id}/refresh`, { method: "POST" })
                          .then((res: any) => {
                            showToast(`Refreshed (${res.total_rows || 0} rows)`);
                            load();
                          })
                          .catch((e) => showToast(e.message))
                      }
                      className="px-2.5 py-1 rounded border hover:bg-blue-500/10"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {locale === "fa" ? "به‌روزرسانی" : "Refresh"}
                    </button>
                    <button
                      type="button"
                      onClick={() => apiFetch(`/data-sources/composite-datasets/${c.id}`, { method: "DELETE" }).then(load)}
                      className="p-1 text-red-500"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        {/* Modal: Delete Dashboards Linked to Data Source */}
        {dashDeleteTarget && (
          <div
            role="dialog"
            aria-modal="true"
            className="fixed inset-0 z-[130] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4"
          >
            <div className="bi-card max-w-lg w-full p-5 space-y-4 shadow-2xl">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: "var(--bi-border)" }}>
                <h3 className="text-sm font-bold flex items-center gap-2 text-amber-600 dark:text-amber-400">
                  <LayoutDashboard className="w-4 h-4" />
                  {isFa
                    ? `حذف داشبوردهای مرتبط با «${dashDeleteTarget.name}»`
                    : `Delete Dashboards for "${dashDeleteTarget.name}"`}
                </h3>
                <button
                  type="button"
                  onClick={() => {
                    setDashDeleteTarget(null);
                    setDashDeps(null);
                  }}
                  className="p-1 rounded-lg hover:bg-slate-500/10"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {!dashDeps ? (
                <div className="text-xs py-6 text-center opacity-70">
                  {isFa ? "در حال بررسی داشبوردهای متصل..." : "Inspecting linked dashboards..."}
                </div>
              ) : (dashDeps.dashboards || []).length === 0 ? (
                <div className="text-xs py-4 text-center opacity-75">
                  {isFa ? "هیچ داشبوردی به این منبع داده متصل نیست." : "No dashboards linked to this source."}
                </div>
              ) : (
                <div className="space-y-3 text-xs">
                  <p style={{ color: "var(--bi-muted)" }}>
                    {isFa
                      ? "داشبوردهای زیر از دیتاست‌های این منبع داده تغذیه می‌کنند. می‌توانید همه یا تعدادی از آن‌ها را بدون حذف منبع داده پاک کنید:"
                      : "Select which linked dashboards to permanently delete (the data source itself stays intact):"}
                  </p>
                  <div className="max-h-56 overflow-y-auto space-y-1.5 border rounded-lg p-2.5" style={{ borderColor: "var(--bi-border)" }}>
                    {(dashDeps.dashboards || []).map((d: any) => {
                      const checked = selectedDashIds.includes(d.id);
                      return (
                        <label
                          key={d.id}
                          className="flex items-center justify-between gap-2 p-2 rounded hover:bg-slate-500/10 cursor-pointer"
                        >
                          <span className="flex items-center gap-2 min-w-0">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) => {
                                if (e.target.checked) setSelectedDashIds((p) => [...p, d.id]);
                                else setSelectedDashIds((p) => p.filter((x) => x !== d.id));
                              }}
                            />
                            <span className="font-semibold truncate">{d.title}</span>
                          </span>
                          <span className="text-[10px] shrink-0 px-1.5 py-0.5 rounded bg-slate-500/10">
                            {d.exclusive
                              ? isFa
                                ? "انحصاری همین منبع"
                                : "Exclusive"
                              : isFa
                              ? "چندمنبعی"
                              : "Shared"}
                          </span>
                        </label>
                      );
                    })}
                  </div>
                  <div className="flex flex-wrap justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => {
                        setDashDeleteTarget(null);
                        setDashDeps(null);
                      }}
                      className="px-3 py-1.5 rounded-lg border font-semibold"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {isFa ? "انصراف" : "Cancel"}
                    </button>
                    <button
                      type="button"
                      disabled={dashDeleteBusy || selectedDashIds.length === 0}
                      onClick={() => handleDeleteSourceDashboards(false)}
                      className="px-3 py-1.5 rounded-lg bg-amber-600 text-white font-semibold hover:bg-amber-700 disabled:opacity-50"
                    >
                      {dashDeleteBusy
                        ? isFa
                          ? "در حال حذف..."
                          : "Deleting..."
                        : isFa
                        ? `حذف موارد انتخاب‌شده (${selectedDashIds.length})`
                        : `Delete Selected (${selectedDashIds.length})`}
                    </button>
                    <button
                      type="button"
                      disabled={dashDeleteBusy}
                      onClick={() => handleDeleteSourceDashboards(true)}
                      className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-semibold hover:bg-rose-700 disabled:opacity-50"
                    >
                      {isFa ? "حذف همه داشبوردهای منبع" : "Delete All Linked Dashboards"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Modal: Complete Cascade Purge of Data Source */}
        {purgeTarget && (
          <div
            role="dialog"
            aria-modal="true"
            className="fixed inset-0 z-[130] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4"
          >
            <div className="bi-card max-w-lg w-full p-5 space-y-4 shadow-2xl border border-rose-500/40">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: "var(--bi-border)" }}>
                <h3 className="text-sm font-bold flex items-center gap-2 text-rose-600 dark:text-rose-400">
                  <AlertTriangle className="w-4 h-4" />
                  {isFa
                    ? `حذف کامل منبع داده «${purgeTarget.name}» و پاکسازی آثار`
                    : `Full Purge: "${purgeTarget.name}"`}
                </h3>
                <button
                  type="button"
                  onClick={() => {
                    setPurgeTarget(null);
                    setPurgeDeps(null);
                  }}
                  className="p-1 rounded-lg hover:bg-slate-500/10"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="space-y-3 text-xs">
                <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 leading-relaxed">
                  {isFa
                    ? "این عملیات علاوه بر حذف منبع داده، تمام دیتاست‌ها، جداول انبار داده (DuckDB)، پایپ‌لاین‌های ETL، نگاشت‌های فرآیندی، فیلدهای فرم متصل، کوئری‌های ذخیره‌شده، تنظیمات ارزیابی عملکرد، داده‌های چارت سازمانی و کش‌ها را به‌طور کامل پاکسازی می‌کند."
                    : "This operation completely purges the data source along with all datasets, DuckDB tables, ETL jobs, process mappings, form field bindings, saved queries, performance configs, org-chart sync records, and caches."}
                </div>

                {purgeDeps && (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                    <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="text-base font-extrabold text-blue-500">{purgeDeps.dataset_count ?? (purgeDeps.datasets?.length || 0)}</div>
                      <div className="text-[10px]" style={{ color: "var(--bi-muted)" }}>{isFa ? "دیتاست" : "Datasets"}</div>
                    </div>
                    <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="text-base font-extrabold text-purple-500">{purgeDeps.dashboard_count ?? (purgeDeps.dashboards?.length || 0)}</div>
                      <div className="text-[10px]" style={{ color: "var(--bi-muted)" }}>{isFa ? "داشبورد متصل" : "Dashboards"}</div>
                    </div>
                    <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="text-base font-extrabold text-amber-500">{purgeDeps.etl_pipeline_count ?? 0}</div>
                      <div className="text-[10px]" style={{ color: "var(--bi-muted)" }}>{isFa ? "پایپ‌لاین ETL" : "ETL Jobs"}</div>
                    </div>
                    <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="text-base font-extrabold text-emerald-500">{purgeDeps.linked_form_count ?? 0}</div>
                      <div className="text-[10px]" style={{ color: "var(--bi-muted)" }}>{isFa ? "فرم متصل" : "Linked Forms"}</div>
                    </div>
                  </div>
                )}

                <div className="space-y-2 pt-1">
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={purgeDeleteDashboards}
                      onChange={(e) => setPurgeDeleteDashboards(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span>
                      <strong>{isFa ? "حذف کامل داشبوردهای ساخته‌شده از این منبع" : "Delete dashboards exclusively built from this source"}</strong>
                      <span className="block text-[10px]" style={{ color: "var(--bi-muted)" }}>
                        {isFa
                          ? "ویجت‌های متعلق به این منبع در داشبوردهای ترکیبی نیز به‌صورت خودکار پاک می‌شوند."
                          : "Widgets referencing this source in multi-source dashboards are also cleaned automatically."}
                      </span>
                    </span>
                  </label>
                  {purgeDeleteDashboards && (
                    <label className="flex items-start gap-2 cursor-pointer ps-4">
                      <input
                        type="checkbox"
                        checked={purgeDeleteAllReferencing}
                        onChange={(e) => setPurgeDeleteAllReferencing(e.target.checked)}
                        className="mt-0.5"
                      />
                      <span className="text-[11px]">
                        {isFa
                          ? "حذف داشبوردهای ترکیبی که حتی یک ویجت از این منبع دارند"
                          : "Also delete shared/multi-source dashboards referencing this source"}
                      </span>
                    </label>
                  )}
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => {
                      setPurgeTarget(null);
                      setPurgeDeps(null);
                    }}
                    className="px-3.5 py-2 rounded-lg border font-semibold"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    {isFa ? "انصراف" : "Cancel"}
                  </button>
                  <button
                    type="button"
                    disabled={purgeBusy}
                    onClick={handleConfirmPurgeSource}
                    className="px-4 py-2 rounded-lg bg-rose-600 text-white font-semibold hover:bg-rose-700 disabled:opacity-50 inline-flex items-center gap-1.5"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    {purgeBusy
                      ? isFa
                        ? "در حال پاکسازی کامل..."
                        : "Purging..."
                      : isFa
                      ? "تایید حذف کامل و پاکسازی آثار"
                      : "Confirm Full Purge"}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
      </PermissionGuard>
    </AppShell>
  );
}
