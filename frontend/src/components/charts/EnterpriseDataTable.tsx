"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Download,
  Filter,
  FolderTree,
  Layers,
  Loader2,
  Pin,
  RotateCcw,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { apiDownload, apiFetch } from "@/lib/api";
import { formatBIExactTooltip, formatBIValue } from "@/lib/chart-registry";
import { useBi } from "@/lib/context";
import type {
  CompositeFilterGroup,
  EnterpriseTableResult,
  EnterpriseTableSettings,
  EnterpriseTableSortSpec,
  WidgetLabelOverrides,
} from "@/types/bi";

interface Props {
  columns: string[];
  rows: Record<string, any>[];
  initialTableData?: EnterpriseTableResult;
  widgetId?: string;
  publicShareToken?: string;
  activeFilters?: any[];
  crossFilters?: any[];
  compositeFilter?: CompositeFilterGroup | null;
  drillStack?: { field: string; value: any }[];
  styleConfig?: Record<string, any>;
  vizConfig?: Record<string, any>;
  visualSpec?: Record<string, any>;
  tableSettings?: EnterpriseTableSettings;
  labelOverrides?: WidgetLabelOverrides;
  abbreviate?: boolean;
  onPointClick?: (field: string, value: any) => void;
}

function normalizeUnitChoice(u?: string | null): "process_type" | "process_instance" | "process_step" {
  const s = String(u || "process_step").trim().toLowerCase();
  if (["process_type", "process", "type"].includes(s)) return "process_type";
  if (["case", "process_instance", "instance", "object", "request"].includes(s)) return "process_instance";
  return "process_step";
}

export default function EnterpriseDataTable({
  columns: rawColumns,
  rows: rawRows,
  initialTableData,
  widgetId,
  publicShareToken,
  activeFilters = [],
  crossFilters = [],
  compositeFilter = null,
  drillStack = [],
  styleConfig = {},
  visualSpec = {},
  tableSettings = {},
  labelOverrides = {},
  abbreviate = false,
  onPointClick,
}: Props) {
  const { locale, activeThemeTokens } = useBi();
  const isFa = locale === "fa";

  const [serverData, setServerData] = useState<EnterpriseTableResult | null>(initialTableData || null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [searchText, setSearchText] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(Number(tableSettings?.page_size || 25));

  const [sortSpecs, setSortSpecs] = useState<EnterpriseTableSortSpec[]>(() =>
    Array.isArray(tableSettings?.sort_specs) ? tableSettings.sort_specs : []
  );
  const [groupBy, setGroupBy] = useState<string[]>(() =>
    Array.isArray(tableSettings?.group_by) ? tableSettings.group_by : []
  );
  const [groupPath, setGroupPath] = useState<{ field: string; value: any }[]>([]);
  const [showGroupPicker, setShowGroupPicker] = useState(false);

  const [showColFilters, setShowColFilters] = useState(false);
  const [colFilters, setColFilters] = useState<Record<string, { operator: string; value: string }>>({});
  const [analysisUnit, setAnalysisUnit] = useState<"process_type" | "process_instance" | "process_step">(() =>
    normalizeUnitChoice(
      initialTableData?.canonical_analysis_unit ||
        initialTableData?.analysis_unit ||
        tableSettings?.analysis_unit ||
        visualSpec?.analysis_unit ||
        "process_step"
    )
  );
  const [density, setDensity] = useState<"comfortable" | "compact">(
    tableSettings?.density || "comfortable"
  );

  const numFmt = styleConfig?.number_format || "number";
  const decimals = Number(styleConfig?.decimals ?? 0);
  const unit = styleConfig?.unit || "";

  useEffect(() => {
    if (initialTableData) {
      setServerData(initialTableData);
      setPage(initialTableData.page || 1);
      if (initialTableData.canonical_analysis_unit || initialTableData.analysis_unit) {
        setAnalysisUnit(normalizeUnitChoice(initialTableData.canonical_analysis_unit || initialTableData.analysis_unit));
      }
      if (Array.isArray(initialTableData.group_by)) {
        setGroupBy(initialTableData.group_by);
      }
      if (Array.isArray(initialTableData.group_path)) {
        setGroupPath(initialTableData.group_path);
      }
      if (Array.isArray(initialTableData.sort_specs)) {
        setSortSpecs(initialTableData.sort_specs);
      }
    }
  }, [initialTableData]);

  useEffect(() => {
    setPageSize(Number(tableSettings?.page_size || 25));
    setDensity(tableSettings?.density || "comfortable");
    if (Array.isArray(tableSettings?.group_by)) {
      setGroupBy(tableSettings.group_by);
      setGroupPath([]);
    }
    if (Array.isArray(tableSettings?.sort_specs)) {
      setSortSpecs(tableSettings.sort_specs);
    }
    if (tableSettings?.analysis_unit) {
      setAnalysisUnit(normalizeUnitChoice(tableSettings.analysis_unit));
    }
  }, [JSON.stringify(tableSettings)]);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchText.trim());
      setPage(1);
    }, 280);
    return () => clearTimeout(t);
  }, [searchText]);

  const compiledColFilters = useMemo(
    () =>
      Object.entries(colFilters)
        .filter(([, cfg]) => cfg.value.trim() !== "" || cfg.operator === "is_null" || cfg.operator === "not_null")
        .map(([col, cfg]) => {
          const op = cfg.operator || "contains";
          let val: any = cfg.value.trim();
          if (op === "between") {
            const parts = val.split(",").map((s: string) => s.trim());
            val = { min: parts[0] ?? "", max: parts[1] ?? "" };
          } else if (op === "in" || op === "not_in") {
            val = val.split(",").map((s: string) => s.trim()).filter(Boolean);
          }
          return {
            field_name: col,
            operator: op,
            value: val,
          };
        }),
    [colFilters]
  );

  const initialSyncedRef = useRef(false);
  const filterKey = useMemo(
    () =>
      JSON.stringify({
        activeFilters,
        crossFilters,
        compositeFilter,
        drillStack,
      }),
    [activeFilters, crossFilters, compositeFilter, drillStack]
  );

  const initialUnitNorm = normalizeUnitChoice(
    initialTableData?.canonical_analysis_unit || initialTableData?.analysis_unit || "process_step"
  );

  // Query backend server-side table engine whenever interactive state changes
  useEffect(() => {
    if (!widgetId) return;
    const isInitialDefault =
      !initialSyncedRef.current &&
      Boolean(initialTableData) &&
      page === (initialTableData?.page || 1) &&
      pageSize === (initialTableData?.page_size || Number(tableSettings?.page_size || 25)) &&
      debouncedSearch === "" &&
      compiledColFilters.length === 0 &&
      JSON.stringify(sortSpecs) === JSON.stringify(initialTableData?.sort_specs || tableSettings?.sort_specs || []) &&
      JSON.stringify(groupBy) === JSON.stringify(initialTableData?.group_by || tableSettings?.group_by || []) &&
      groupPath.length === 0 &&
      analysisUnit === initialUnitNorm;

    if (isInitialDefault) {
      initialSyncedRef.current = true;
      return;
    }
    initialSyncedRef.current = true;

    let cancelled = false;
    setLoading(true);
    setErrorMsg(null);

    const endpoint = publicShareToken
      ? `/dashboards/public/${publicShareToken}/widgets/${widgetId}/table`
      : `/dashboards/widgets/${widgetId}/table`;

    apiFetch<EnterpriseTableResult>(endpoint, {
      method: "POST",
      body: JSON.stringify({
        active_filters: activeFilters,
        cross_filters: crossFilters,
        composite_filter: compositeFilter,
        drill_stack: drillStack,
        page,
        page_size: pageSize,
        sort_by: sortSpecs[0]?.field || null,
        sort_dir: sortSpecs[0]?.dir || "desc",
        sort_specs: sortSpecs,
        group_by: groupBy,
        group_path: groupPath,
        group_sort_by: tableSettings?.group_sort_by || null,
        search: debouncedSearch || null,
        column_filters: compiledColFilters,
        analysis_unit_override: analysisUnit,
      }),
    })
      .then((res) => {
        if (!cancelled) setServerData(res);
      })
      .catch((err: any) => {
        if (!cancelled) setErrorMsg(err?.message || (isFa ? "خطا در بارگذاری جدول" : "Table query failed"));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [
    widgetId,
    publicShareToken,
    page,
    pageSize,
    JSON.stringify(sortSpecs),
    JSON.stringify(groupBy),
    JSON.stringify(groupPath),
    debouncedSearch,
    JSON.stringify(compiledColFilters),
    analysisUnit,
    filterKey,
  ]);

  // Client fallback when widgetId is absent (e.g. Live Preview inside PropertiesPanel)
  const localComputed = useMemo(() => {
    const baseCols = rawColumns.length > 0 ? rawColumns : Object.keys(rawRows[0] || {});
    const colLabelMap: Record<string, string> = {
      ...(tableSettings?.column_labels || {}),
      ...(labelOverrides?.columns || {}),
    };
    const hiddenSet = new Set(tableSettings?.hidden_columns || []);
    const visibleList =
      tableSettings?.visible_columns && tableSettings.visible_columns.length > 0
        ? tableSettings.visible_columns.filter((c) => baseCols.includes(c))
        : baseCols.filter((c) => !hiddenSet.has(c));

    let ordered = [...visibleList];
    if (tableSettings?.column_order && tableSettings.column_order.length > 0) {
      const ord = tableSettings.column_order.filter((c) => visibleList.includes(c));
      const rest = visibleList.filter((c) => !ord.includes(c));
      ordered = [...ord, ...rest];
    }
    const pinnedSet = new Set((tableSettings?.pinned_columns || []).filter((c) => ordered.includes(c)));
    const finalCols = [
      ...ordered.filter((c) => pinnedSet.has(c)),
      ...ordered.filter((c) => !pinnedSet.has(c)),
    ];

    const filtered = rawRows.filter((r) => {
      if (debouncedSearch) {
        const s = debouncedSearch.toLowerCase();
        if (!finalCols.some((c) => String(r[c] ?? "").toLowerCase().includes(s))) return false;
      }
      for (const cf of compiledColFilters) {
        const rv = r[cf.field_name];
        const rs = String(rv ?? "").toLowerCase();
        const cv = String(cf.value ?? "").toLowerCase();
        if (cf.operator === "contains" && !rs.includes(cv)) return false;
        if (cf.operator === "eq" && rs !== cv) return false;
        if (cf.operator === "neq" && rs === cv) return false;
        if (cf.operator === "gt" && !(Number(rv) > Number(cf.value))) return false;
        if (cf.operator === "gte" && !(Number(rv) >= Number(cf.value))) return false;
        if (cf.operator === "lt" && !(Number(rv) < Number(cf.value))) return false;
        if (cf.operator === "lte" && !(Number(rv) <= Number(cf.value))) return false;
        if (cf.operator === "is_null" && rv !== null && rv !== undefined && String(rv) !== "") return false;
        if (cf.operator === "not_null" && (rv === null || rv === undefined || String(rv) === "")) return false;
      }
      return true;
    });

    const sorted = [...filtered].sort((a, b) => {
      for (const sp of sortSpecs) {
        const va = a[sp.field];
        const vb = b[sp.field];
        const cmp =
          typeof va === "number" && typeof vb === "number"
            ? va - vb
            : String(va ?? "").localeCompare(String(vb ?? ""));
        if (cmp !== 0) return sp.dir === "asc" ? cmp : -cmp;
      }
      return 0;
    });

    const total = sorted.length;
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const safePage = Math.min(page, totalPages);
    const pagedRows = sorted.slice((safePage - 1) * pageSize, safePage * pageSize);

    const summaryFooter: Record<string, { sum: number; avg: number; count: number; min: number; max: number }> = {};
    if (tableSettings?.show_summary_footer !== false) {
      for (const c of finalCols) {
        const nums = sorted.map((r) => r[c]).filter((v) => typeof v === "number" && !Number.isNaN(v)) as number[];
        if (nums.length > 0) {
          const sum = nums.reduce((a, b) => a + b, 0);
          summaryFooter[c] = {
            sum,
            avg: sum / nums.length,
            count: nums.length,
            min: Math.min(...nums),
            max: Math.max(...nums),
          };
        }
      }
    }

    return {
      columns: finalCols,
      column_labels: colLabelMap,
      column_formats: tableSettings?.column_formats || {},
      column_alignments: tableSettings?.column_alignments || {},
      column_widths: tableSettings?.column_widths || {},
      pinned_columns: Array.from(pinnedSet),
      rows: pagedRows,
      page: safePage,
      page_size: pageSize,
      total_rows: total,
      total_pages: totalPages,
      summary_footer: summaryFooter,
    } as EnterpriseTableResult;
  }, [rawColumns, rawRows, tableSettings, labelOverrides, debouncedSearch, compiledColFilters, sortSpecs, page, pageSize]);

  const activeResult = serverData || localComputed;
  const cols = activeResult.columns || [];
  const colLabels = activeResult.column_labels || {};
  const colFormats = { ...(tableSettings?.column_formats || {}), ...(activeResult.column_formats || {}) };
  const colAlignments = { ...(tableSettings?.column_alignments || {}), ...(activeResult.column_alignments || {}) };
  const colWidths = { ...(tableSettings?.column_widths || {}), ...(activeResult.column_widths || {}) };
  const pinnedCols = activeResult.pinned_columns || [];
  const rows = activeResult.rows || [];
  const summaryFooter = activeResult.summary_footer || {};
  const dqSummary = activeResult.data_quality_summary || {};
  const totalRows = activeResult.total_rows ?? rows.length;
  const totalPages = Math.max(1, activeResult.total_pages || 1);
  const currentPage = Math.min(activeResult.page || page, totalPages);
  const isGroupedView = Boolean(activeResult.is_grouped);
  const activeGroupCol = groupBy[groupPath.length] || cols[0] || "";

  const valueOverrides = labelOverrides?.values || {};
  const formatCellDisplay = (col: string, val: any): string => {
    if (val === null || val === undefined) return "—";
    const explicitFmt = colFormats[col];
    if (typeof val === "number") {
      if (explicitFmt === "duration_hours") {
        return `${formatBIValue(val, "number", 1, "", false)} ${isFa ? "ساعت" : "h"}`;
      }
      const fmt = explicitFmt || (col.includes("pct") || col.includes("percent") || col.includes("rate") ? "percentage" : numFmt);
      const dec = fmt === "percentage" ? 1 : decimals;
      return formatBIValue(val, fmt, dec, unit, fmt === "percentage" ? false : abbreviate);
    }
    if (explicitFmt === "boolean") {
      const s = String(val).toLowerCase();
      if (["true", "1", "yes"].includes(s)) return isFa ? "بله" : "Yes";
      if (["false", "0", "no"].includes(s)) return isFa ? "خیر" : "No";
    }
    const rawStr = String(val);
    return valueOverrides[rawStr] || rawStr;
  };

  const getHeaderLabel = (col: string) =>
    labelOverrides?.columns?.[col] || colLabels[col] || col.replace(/_/g, " ");

  const firstClickCol = visualSpec?.x_field || cols[0] || "label";
  const canSwitchGrains = Boolean(
    widgetId &&
      (visualSpec?.case_id_field ||
        tableSettings?.case_id_field ||
        activeResult.effective_case_id_field ||
        activeResult.effective_process_type_field ||
        cols.some((c) =>
          ["object_id", "request_code", "case_id", "request_id", "process_name", "process_type"].includes(c.toLowerCase())
        ))
  );

  const cellPad = density === "compact" ? "px-2 py-1" : "px-2.5 py-2";

  const handleHeaderSortClick = (col: string, shiftKey: boolean) => {
    setSortSpecs((prev) => {
      const idx = prev.findIndex((s) => s.field === col);
      if (shiftKey) {
        if (idx >= 0) {
          const nextDir = prev[idx].dir === "desc" ? "asc" : null;
          if (!nextDir) return prev.filter((s) => s.field !== col);
          return prev.map((s, i) => (i === idx ? { ...s, dir: nextDir } : s));
        }
        return [...prev, { field: col, dir: "desc" }];
      }
      if (idx >= 0 && prev.length === 1) {
        return [{ field: col, dir: prev[idx].dir === "desc" ? "asc" : "desc" }];
      }
      return [{ field: col, dir: "desc" }];
    });
    setPage(1);
  };

  const handleRowClick = (r: Record<string, any>) => {
    if (isGroupedView && activeGroupCol && groupPath.length < groupBy.length) {
      const nextVal = r[activeGroupCol] ?? r[cols[0]];
      if (nextVal !== undefined) {
        setGroupPath((prev) => [...prev, { field: activeGroupCol, value: nextVal }]);
        setPage(1);
        return;
      }
    }
    onPointClick?.(firstClickCol, r[firstClickCol]);
  };

  return (
    <div className="h-full flex flex-col gap-2 text-xs">
      {/* Enterprise Table Toolbar */}
      <div className="flex flex-wrap items-center gap-1.5 justify-between">
        <div
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border flex-1 min-w-[150px]"
          style={{ borderColor: activeThemeTokens.border, background: "var(--bi-surface)" }}
        >
          <Search className="w-3.5 h-3.5 opacity-60 shrink-0" />
          <input
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder={isFa ? "جستجو در تمام ستون‌ها..." : "Search across columns..."}
            className="bg-transparent outline-none flex-1 min-w-0 text-xs"
          />
          {loading && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-500 shrink-0" />}
        </div>

        <div className="flex flex-wrap items-center gap-1">
          {/* 3-Grain Analysis Unit Selector */}
          {canSwitchGrains && (
            <div
              className="inline-flex rounded-lg border overflow-hidden text-[10px] font-semibold"
              style={{ borderColor: activeThemeTokens.border }}
              title={isFa ? "انتخاب واحد تحلیل جدول (نوع فرایند / پرونده / مرحله)" : "Switch 3-grain analysis unit"}
            >
              {(
                [
                  { id: "process_type", fa: "نوع فرایند", en: "Process" },
                  { id: "process_instance", fa: "پرونده", en: "Case" },
                  { id: "process_step", fa: "مرحله/ردیف", en: "Step" },
                ] as const
              ).map((g) => (
                <button
                  key={g.id}
                  type="button"
                  onClick={() => {
                    setAnalysisUnit(g.id);
                    setGroupPath([]);
                    setPage(1);
                  }}
                  className="px-2 py-1 transition"
                  style={{
                    background: analysisUnit === g.id ? "var(--bi-primary)" : "transparent",
                    color: analysisUnit === g.id ? "#fff" : "var(--bi-text)",
                  }}
                >
                  {isFa ? g.fa : g.en}
                </button>
              ))}
            </div>
          )}

          {/* Multi-level Group-By Toggle */}
          <button
            type="button"
            onClick={() => setShowGroupPicker((v) => !v)}
            className={`px-2 py-1 rounded-lg border text-[11px] font-semibold flex items-center gap-1 transition ${
              showGroupPicker || groupBy.length > 0 ? "border-violet-500/60 bg-violet-500/10 text-violet-500" : ""
            }`}
            style={{ borderColor: showGroupPicker || groupBy.length > 0 ? undefined : activeThemeTokens.border }}
            title={isFa ? "گروه‌بندی چندسطحی ردیف‌ها" : "Multi-level Grouping"}
          >
            <FolderTree className="w-3 h-3" />
            <span className="hidden sm:inline">{isFa ? "گروه‌بندی" : "Group"}</span>
            {groupBy.length > 0 && (
              <span className="px-1 rounded bg-violet-500 text-white text-[9px]">{groupBy.length}</span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setShowColFilters((v) => !v)}
            className={`px-2 py-1 rounded-lg border text-[11px] font-semibold flex items-center gap-1 transition ${
              showColFilters || compiledColFilters.length > 0 ? "border-blue-500/60 bg-blue-500/10 text-blue-500" : ""
            }`}
            style={{ borderColor: showColFilters || compiledColFilters.length > 0 ? undefined : activeThemeTokens.border }}
            title={isFa ? "فیلتر روی ستون‌ها" : "Column Filters"}
          >
            <Filter className="w-3 h-3" />
            <span className="hidden sm:inline">{isFa ? "فیلتر ستون" : "Columns"}</span>
            {compiledColFilters.length > 0 && (
              <span className="px-1 rounded bg-blue-500 text-white text-[9px]">{compiledColFilters.length}</span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setDensity((d) => (d === "compact" ? "comfortable" : "compact"))}
            className="px-2 py-1 rounded-lg border text-[11px] font-medium flex items-center gap-1"
            style={{ borderColor: activeThemeTokens.border }}
            title={isFa ? "تغییر تراکم جدول" : "Toggle table density"}
          >
            <SlidersHorizontal className="w-3 h-3" />
            <span className="hidden md:inline">{density === "compact" ? (isFa ? "فشرده" : "Compact") : (isFa ? "استاندارد" : "Comfort")}</span>
          </button>

          {widgetId && !publicShareToken && (
            <button
              type="button"
              onClick={() =>
                apiDownload(
                  `/exports/widgets/${widgetId}/xlsx`,
                  `table_${widgetId.slice(0, 8)}.xlsx`,
                  {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                      active_filters: activeFilters,
                      cross_filters: crossFilters,
                      composite_filter: compositeFilter,
                      drill_stack: drillStack,
                      search: debouncedSearch || null,
                      column_filters: compiledColFilters,
                      sort_specs: sortSpecs,
                      sort_by: sortSpecs[0]?.field || null,
                      sort_dir: sortSpecs[0]?.dir || "desc",
                      group_by: groupBy,
                      group_path: groupPath,
                      analysis_unit_override: analysisUnit,
                    }),
                  }
                )
              }
              className="px-2 py-1 rounded-lg border text-[11px] font-semibold flex items-center gap-1 hover:opacity-80"
              style={{ borderColor: activeThemeTokens.border }}
              title={isFa ? "خروجی Excel منطبق با نمای فعلی جدول (فیلتر، گروه‌بندی، سورت و ستون محاسباتی)" : "Export Excel matching current table view"}
            >
              <Download className="w-3 h-3" />
              <span>Excel</span>
            </button>
          )}
        </div>
      </div>

      {/* Multi-level Group-By Builder & Breadcrumbs */}
      {(showGroupPicker || groupPath.length > 0) && (
        <div
          className="p-2 rounded-lg border flex flex-wrap items-center justify-between gap-2 text-[11px]"
          style={{ borderColor: activeThemeTokens.border, background: "rgba(139,92,246,0.05)" }}
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-bold opacity-80 flex items-center gap-1">
              <Layers className="w-3 h-3 text-violet-500" />
              {isFa ? "سطوح گروه‌بندی:" : "Group Levels:"}
            </span>
            {groupBy.map((gb, idx) => (
              <span
                key={`${gb}-${idx}`}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-violet-500/15 text-violet-600 dark:text-violet-300 font-semibold"
              >
                <span>{idx + 1}. {getHeaderLabel(gb)}</span>
                <button
                  type="button"
                  onClick={() => {
                    setGroupBy((prev) => prev.filter((_, j) => j !== idx));
                    setGroupPath([]);
                    setPage(1);
                  }}
                  className="text-red-500 hover:opacity-80"
                >
                  ×
                </button>
              </span>
            ))}
            {showGroupPicker && (
              <select
                value=""
                onChange={(e) => {
                  const col = e.target.value;
                  if (col && !groupBy.includes(col)) {
                    setGroupBy((prev) => [...prev, col]);
                    setGroupPath([]);
                    setPage(1);
                  }
                }}
                className="px-2 py-0.5 rounded border bg-transparent text-[10px]"
                style={{ borderColor: activeThemeTokens.border }}
              >
                <option value="">{isFa ? "+ افزودن ستون گروه..." : "+ Add group column..."}</option>
                {(rawColumns.length > 0 ? rawColumns : cols)
                  .filter((c) => !groupBy.includes(c))
                  .map((c) => (
                    <option key={c} value={c}>{getHeaderLabel(c)}</option>
                  ))}
              </select>
            )}
          </div>

          {groupPath.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 text-[10px]">
              <button
                type="button"
                onClick={() => {
                  setGroupPath([]);
                  setPage(1);
                }}
                className="text-blue-500 hover:underline font-semibold"
              >
                {isFa ? "همه گروه‌ها" : "All Groups"}
              </button>
              {groupPath.map((gp, idx) => (
                <React.Fragment key={idx}>
                  <span>/</span>
                  <button
                    type="button"
                    onClick={() => {
                      setGroupPath(groupPath.slice(0, idx + 1));
                      setPage(1);
                    }}
                    className="text-blue-500 hover:underline font-semibold"
                  >
                    {getHeaderLabel(gp.field)}: {String(gp.value)}
                  </button>
                </React.Fragment>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Inline Column Filter Row */}
      {showColFilters && cols.length > 0 && (
        <div
          className="p-2 rounded-lg border flex flex-wrap items-center gap-1.5 text-[11px]"
          style={{ borderColor: activeThemeTokens.border, background: "rgba(100,116,139,0.05)" }}
        >
          {cols.slice(0, 10).map((c) => {
            const cur = colFilters[c] || { operator: "contains", value: "" };
            const needsVal = cur.operator !== "is_null" && cur.operator !== "not_null";
            return (
              <div key={c} className="flex items-center gap-1 px-1.5 py-1 rounded border bg-transparent" style={{ borderColor: activeThemeTokens.border }}>
                <span className="font-semibold opacity-80 max-w-[90px] truncate">{getHeaderLabel(c)}:</span>
                <select
                  value={cur.operator}
                  onChange={(e) => {
                    setColFilters((p) => ({ ...p, [c]: { ...cur, operator: e.target.value } }));
                    setPage(1);
                  }}
                  className="bg-transparent outline-none text-[10px]"
                >
                  <option value="contains">{isFa ? "شامل" : "contains"}</option>
                  <option value="eq">=</option>
                  <option value="neq">!=</option>
                  <option value="in">IN</option>
                  <option value="gt">&gt;</option>
                  <option value="gte">&gt;=</option>
                  <option value="lt">&lt;</option>
                  <option value="lte">&lt;=</option>
                  <option value="between">{isFa ? "بین" : "between"}</option>
                  <option value="is_null">{isFa ? "خالی" : "null"}</option>
                  <option value="not_null">{isFa ? "غیرخالی" : "not null"}</option>
                </select>
                {needsVal && (
                  <input
                    value={cur.value}
                    onChange={(e) => {
                      setColFilters((p) => ({ ...p, [c]: { ...cur, value: e.target.value } }));
                      setPage(1);
                    }}
                    placeholder={cur.operator === "between" ? "10,50" : isFa ? "مقدار..." : "val..."}
                    className="bg-transparent outline-none w-16 text-[10px]"
                  />
                )}
              </div>
            );
          })}
          {compiledColFilters.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setColFilters({});
                setPage(1);
              }}
              className="px-2 py-1 rounded border text-[10px] text-red-500 flex items-center gap-1"
              style={{ borderColor: activeThemeTokens.border }}
            >
              <RotateCcw className="w-3 h-3" /> {isFa ? "پاک کردن" : "Clear"}
            </button>
          )}
        </div>
      )}

      {errorMsg && (
        <div className="px-2.5 py-1.5 rounded border border-red-500/40 bg-red-500/10 text-red-500 text-[11px]">
          {errorMsg}
        </div>
      )}

      {/* Main Scrollable Grid Table */}
      <div className="flex-1 overflow-auto rounded-lg border relative" style={{ borderColor: activeThemeTokens.border }}>
        <table className="w-full min-w-[480px] text-[11px] sm:text-xs text-start border-collapse">
          <thead className="sticky top-0 z-10 shadow-xs" style={{ background: activeThemeTokens.surface }}>
            <tr>
              {cols.map((c) => {
                const isPinned = pinnedCols.includes(c);
                const sortIdx = sortSpecs.findIndex((s) => s.field === c);
                const activeSort = sortIdx >= 0 ? sortSpecs[sortIdx] : null;
                const wPx = colWidths[c];
                return (
                  <th
                    key={c}
                    onClick={(ev) => handleHeaderSortClick(c, ev.shiftKey)}
                    className={`${cellPad} font-bold border-b cursor-pointer select-none whitespace-nowrap ${
                      isPinned ? "sticky start-0 z-20" : ""
                    }`}
                    style={{
                      borderColor: activeThemeTokens.border,
                      background: activeThemeTokens.surface,
                      width: wPx ? `${wPx}px` : undefined,
                      minWidth: wPx ? `${wPx}px` : undefined,
                    }}
                    title={isFa ? "کلیک برای مرتب‌سازی · Shift+کلیک برای مرتب‌سازی چندستونه" : "Click to sort · Shift+Click for multi-column sort"}
                  >
                    <span className="inline-flex items-center gap-1">
                      {isPinned && <Pin className="w-3 h-3 text-blue-500" />}
                      <span>{getHeaderLabel(c)}</span>
                      {activeSort && (
                        <span className="text-blue-500 font-mono text-[10px]">
                          {activeSort.dir === "asc" ? "↑" : "↓"}
                          {sortSpecs.length > 1 ? sortIdx + 1 : ""}
                        </span>
                      )}
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>

          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={Math.max(1, cols.length)} className="py-8 text-center opacity-60 text-xs">
                  {loading
                    ? isFa ? "در حال واکشی داده‌ها..." : "Loading records..."
                    : isFa ? "رکوردی مطابق با فیلتر فعلی یافت نشد." : "No matching records found."}
                </td>
              </tr>
            ) : (
              rows.map((r, idx) => (
                <tr
                  key={idx}
                  onClick={() => handleRowClick(r)}
                  className={`border-b transition hover:bg-blue-500/10 ${
                    isGroupedView || onPointClick ? "cursor-pointer" : ""
                  } ${idx % 2 === 1 ? "bg-slate-500/[0.03]" : ""}`}
                  style={{ borderColor: activeThemeTokens.border }}
                >
                  {cols.map((c) => {
                    const v = r[c];
                    const isNum = typeof v === "number";
                    const isPinned = pinnedCols.includes(c);
                    const align = colAlignments[c];
                    const alignCls =
                      align === "center"
                        ? "text-center"
                        : align === "end" || align === "right"
                        ? "text-end"
                        : align === "start" || align === "left"
                        ? "text-start"
                        : "";
                    return (
                      <td
                        key={c}
                        className={`${cellPad} whitespace-nowrap ${isNum ? "font-mono" : ""} ${alignCls} ${
                          isPinned ? "sticky start-0 font-semibold" : ""
                        }`}
                        style={{
                          background: isPinned ? activeThemeTokens.card_bg : undefined,
                        }}
                        title={
                          isNum
                            ? formatBIExactTooltip(v, colFormats[c] || (c.includes("pct") ? "percentage" : numFmt), decimals, unit)
                            : String(v ?? "")
                        }
                      >
                        {formatCellDisplay(c, v)}
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>

          {/* Numeric Summary Footer */}
          {Object.keys(summaryFooter).length > 0 && rows.length > 0 && (
            <tfoot className="sticky bottom-0 z-10 font-bold" style={{ background: activeThemeTokens.surface }}>
              <tr className="border-t-2" style={{ borderColor: activeThemeTokens.border }}>
                {cols.map((c, idx) => {
                  const sf = summaryFooter[c];
                  const showSum = !tableSettings?.summary_mode || tableSettings.summary_mode === "sum" || tableSettings.summary_mode === "both";
                  const showAvg = !tableSettings?.summary_mode || tableSettings.summary_mode === "avg" || tableSettings.summary_mode === "both";
                  return (
                    <td key={c} className={`${cellPad} whitespace-nowrap text-[10px] sm:text-[11px]`}>
                      {sf ? (
                        <div className="flex flex-col leading-tight">
                          {showSum && sf.sum !== undefined && (
                            <span>
                              {isFa ? "جمع:" : "Sum:"} {formatBIValue(sf.sum, colFormats[c] || numFmt, decimals, unit, abbreviate)}
                            </span>
                          )}
                          {showAvg && sf.avg !== undefined && (
                            <span className="opacity-75 font-normal">
                              {isFa ? "میانگین:" : "Avg:"} {formatBIValue(sf.avg, colFormats[c] || numFmt, 1, unit, abbreviate)}
                            </span>
                          )}
                          {sf.median !== undefined && (
                            <span className="opacity-65 font-normal text-[9px]">
                              {isFa ? "میانه:" : "Med:"} {formatBIValue(sf.median, colFormats[c] || numFmt, 1, unit, abbreviate)}
                              {sf.p90 !== undefined ? ` | P90: ${formatBIValue(sf.p90, colFormats[c] || numFmt, 1, unit, abbreviate)}` : ""}
                            </span>
                          )}
                        </div>
                      ) : idx === 0 ? (
                        <span>{isFa ? "خلاصه کل" : "Total"}</span>
                      ) : (
                        ""
                      )}
                    </td>
                  );
                })}
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {/* Server-side Pagination + Data Quality Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]" style={{ color: "var(--bi-muted)" }}>
        <div className="flex flex-wrap items-center gap-2">
          <span>
            {isFa
              ? `نمایش ${rows.length} از ${totalRows.toLocaleString("fa-IR")} ${isGroupedView ? "گروه" : analysisUnit === "process_type" ? "فرایند" : analysisUnit === "process_instance" ? "پرونده" : "ردیف"}`
              : `Showing ${rows.length} of ${totalRows.toLocaleString()} rows`}
          </span>
          {activeResult.execution_ms !== undefined && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
              {activeResult.execution_ms} ms
            </span>
          )}
          {dqSummary && (Number(dqSummary.negative_wait_count || 0) > 0 || Number(dqSummary.multi_active_cases || 0) > 0) && (
            <span
              className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-600 dark:text-amber-400 inline-flex items-center gap-1"
              title={
                isFa
                  ? `انتظار منفی اصلاح‌شده: ${dqSummary.negative_wait_count || 0} | پرونده چندوضعیتی: ${dqSummary.multi_active_cases || 0}`
                  : `Negative waits: ${dqSummary.negative_wait_count || 0} | Multi-active cases: ${dqSummary.multi_active_cases || 0}`
              }
            >
              <AlertCircle className="w-3 h-3" />
              {isFa
                ? `کیفیت داده: ${dqSummary.negative_wait_count || 0} انتظار منفی`
                : `DQ: ${dqSummary.negative_wait_count || 0} neg waits`}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <select
            value={pageSize}
            onChange={(e) => {
              setPageSize(Number(e.target.value));
              setPage(1);
            }}
            className="px-1.5 py-0.5 rounded border bg-transparent text-[11px]"
            style={{ borderColor: activeThemeTokens.border }}
          >
            {[15, 25, 50, 100, 200].map((ps) => (
              <option key={ps} value={ps}>
                {ps} / {isFa ? "صفحه" : "pg"}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={currentPage <= 1 || loading}
            onClick={() => setPage(1)}
            className="p-1 rounded border disabled:opacity-40"
            style={{ borderColor: activeThemeTokens.border }}
          >
            {isFa ? <ChevronsRight className="w-3.5 h-3.5" /> : <ChevronsLeft className="w-3.5 h-3.5" />}
          </button>
          <button
            type="button"
            disabled={currentPage <= 1 || loading}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="p-1 rounded border disabled:opacity-40"
            style={{ borderColor: activeThemeTokens.border }}
          >
            {isFa ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronLeft className="w-3.5 h-3.5" />}
          </button>
          <span className="px-2 font-semibold">
            {currentPage} / {totalPages}
          </span>
          <button
            type="button"
            disabled={currentPage >= totalPages || loading}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            className="p-1 rounded border disabled:opacity-40"
            style={{ borderColor: activeThemeTokens.border }}
          >
            {isFa ? <ChevronLeft className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </button>
          <button
            type="button"
            disabled={currentPage >= totalPages || loading}
            onClick={() => setPage(totalPages)}
            className="p-1 rounded border disabled:opacity-40"
            style={{ borderColor: activeThemeTokens.border }}
          >
            {isFa ? <ChevronsLeft className="w-3.5 h-3.5" /> : <ChevronsRight className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>
    </div>
  );
}
