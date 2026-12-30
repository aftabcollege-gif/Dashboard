"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Download,
  Filter,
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
  const [sortBy, setSortBy] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [showColFilters, setShowColFilters] = useState(false);
  const [colFilters, setColFilters] = useState<Record<string, { operator: string; value: string }>>({});
  const [analysisUnit, setAnalysisUnit] = useState<"row" | "case">(
    ((tableSettings?.analysis_unit || visualSpec?.analysis_unit || "row") === "case" ? "case" : "row")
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
      if (initialTableData.analysis_unit === "case" || initialTableData.analysis_unit === "row") {
        setAnalysisUnit(initialTableData.analysis_unit);
      }
    }
  }, [initialTableData]);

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
        .map(([col, cfg]) => ({
          field_name: col,
          operator: cfg.operator || "contains",
          value: cfg.value.trim(),
        })),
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
      sortBy === null &&
      analysisUnit === ((initialTableData?.analysis_unit === "case" ? "case" : "row"));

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
        sort_by: sortBy,
        sort_dir: sortDir,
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
    sortBy,
    sortDir,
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
    const visibleList = tableSettings?.visible_columns && tableSettings.visible_columns.length > 0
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
        if (cf.operator === "gt" && !(Number(rv) > Number(cf.value))) return false;
        if (cf.operator === "lt" && !(Number(rv) < Number(cf.value))) return false;
      }
      return true;
    });

    const sorted = [...filtered].sort((a, b) => {
      if (!sortBy) return 0;
      const va = a[sortBy];
      const vb = b[sortBy];
      const cmp =
        typeof va === "number" && typeof vb === "number"
          ? va - vb
          : String(va ?? "").localeCompare(String(vb ?? ""));
      return sortDir === "asc" ? cmp : -cmp;
    });

    const total = sorted.length;
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const safePage = Math.min(page, totalPages);
    const pagedRows = sorted.slice((safePage - 1) * pageSize, safePage * pageSize);

    const summaryFooter: Record<string, { sum: number; avg: number; count: number }> = {};
    if (tableSettings?.show_summary_footer !== false) {
      for (const c of finalCols) {
        const nums = sorted
          .map((r) => r[c])
          .filter((v) => typeof v === "number" && !Number.isNaN(v)) as number[];
        if (nums.length > 0) {
          const sum = nums.reduce((a, b) => a + b, 0);
          summaryFooter[c] = { sum, avg: sum / nums.length, count: nums.length };
        }
      }
    }

    return {
      columns: finalCols,
      column_labels: colLabelMap,
      pinned_columns: Array.from(pinnedSet),
      rows: pagedRows,
      page: safePage,
      page_size: pageSize,
      total_rows: total,
      total_pages: totalPages,
      summary_footer: summaryFooter,
    } as EnterpriseTableResult;
  }, [rawColumns, rawRows, tableSettings, labelOverrides, debouncedSearch, compiledColFilters, sortBy, sortDir, page, pageSize]);

  const activeResult = serverData || localComputed;
  const cols = activeResult.columns || [];
  const colLabels = activeResult.column_labels || {};
  const pinnedCols = activeResult.pinned_columns || [];
  const rows = activeResult.rows || [];
  const summaryFooter = activeResult.summary_footer || {};
  const totalRows = activeResult.total_rows ?? rows.length;
  const totalPages = Math.max(1, activeResult.total_pages || 1);
  const currentPage = Math.min(activeResult.page || page, totalPages);

  const valueOverrides = labelOverrides?.values || {};
  const formatCellDisplay = (col: string, val: any): string => {
    if (val === null || val === undefined) return "—";
    if (typeof val === "number") {
      const fmt = col.includes("pct") || col.includes("percent") ? "percentage" : numFmt;
      return formatBIValue(val, fmt, decimals, unit, col.includes("pct") ? false : abbreviate);
    }
    const rawStr = String(val);
    return valueOverrides[rawStr] || rawStr;
  };

  const getHeaderLabel = (col: string) =>
    labelOverrides?.columns?.[col] || colLabels[col] || col.replace(/_/g, " ");

  const firstClickCol = visualSpec?.x_field || cols[0] || "label";
  const hasCaseGrainHint = Boolean(
    visualSpec?.case_id_field ||
      tableSettings?.case_id_field ||
      cols.some((c) => ["object_id", "request_code", "case_id", "request_id"].includes(c.toLowerCase()))
  );

  const cellPad = density === "compact" ? "px-2 py-1" : "px-2.5 py-2";

  return (
    <div className="h-full flex flex-col gap-2 text-xs">
      {/* Enterprise Table Toolbar */}
      <div className="flex flex-wrap items-center gap-1.5 justify-between">
        <div
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border flex-1 min-w-[160px]"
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
          {hasCaseGrainHint && widgetId && (
            <div
              className="inline-flex rounded-lg border overflow-hidden text-[10px] font-semibold"
              style={{ borderColor: activeThemeTokens.border }}
              title={isFa ? "تغییر واحد تحلیل جدول (ردیف/رویداد در برابر پرونده)" : "Switch table analysis grain"}
            >
              <button
                type="button"
                onClick={() => {
                  setAnalysisUnit("row");
                  setPage(1);
                }}
                className="px-2 py-1 transition"
                style={{
                  background: analysisUnit === "row" ? "var(--bi-primary)" : "transparent",
                  color: analysisUnit === "row" ? "#fff" : "var(--bi-text)",
                }}
              >
                {isFa ? "سطح ردیف" : "Row"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setAnalysisUnit("case");
                  setPage(1);
                }}
                className="px-2 py-1 transition"
                style={{
                  background: analysisUnit === "case" ? "var(--bi-primary)" : "transparent",
                  color: analysisUnit === "case" ? "#fff" : "var(--bi-text)",
                }}
              >
                {isFa ? "سطح پرونده" : "Case"}
              </button>
            </div>
          )}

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
            <span>{isFa ? "فیلتر ستون" : "Columns"}</span>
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
            <span className="hidden sm:inline">{density === "compact" ? (isFa ? "فشرده" : "Compact") : (isFa ? "استاندارد" : "Comfort")}</span>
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
                    }),
                  }
                )
              }
              className="px-2 py-1 rounded-lg border text-[11px] font-semibold flex items-center gap-1 hover:opacity-80"
              style={{ borderColor: activeThemeTokens.border }}
              title={isFa ? "خروجی Excel با فیلترها و برچسب‌های فعلی" : "Export Excel with active filters & labels"}
            >
              <Download className="w-3 h-3" />
              <span>Excel</span>
            </button>
          )}
        </div>
      </div>

      {/* Inline Column Filter Row */}
      {showColFilters && cols.length > 0 && (
        <div
          className="p-2 rounded-lg border flex flex-wrap items-center gap-1.5 text-[11px]"
          style={{ borderColor: activeThemeTokens.border, background: "rgba(100,116,139,0.05)" }}
        >
          {cols.slice(0, 8).map((c) => {
            const cur = colFilters[c] || { operator: "contains", value: "" };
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
                  <option value="gt">&gt;</option>
                  <option value="lt">&lt;</option>
                </select>
                <input
                  value={cur.value}
                  onChange={(e) => {
                    setColFilters((p) => ({ ...p, [c]: { ...cur, value: e.target.value } }));
                    setPage(1);
                  }}
                  placeholder={isFa ? "مقدار..." : "val..."}
                  className="bg-transparent outline-none w-16 text-[10px]"
                />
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
                return (
                  <th
                    key={c}
                    onClick={() => {
                      if (sortBy === c) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
                      else {
                        setSortBy(c);
                        setSortDir("desc");
                      }
                      setPage(1);
                    }}
                    className={`${cellPad} font-bold border-b cursor-pointer select-none whitespace-nowrap ${
                      isPinned ? "sticky start-0 z-20" : ""
                    }`}
                    style={{
                      borderColor: activeThemeTokens.border,
                      background: activeThemeTokens.surface,
                    }}
                  >
                    <span className="inline-flex items-center gap-1">
                      {isPinned && <Pin className="w-3 h-3 text-blue-500" />}
                      <span>{getHeaderLabel(c)}</span>
                      {sortBy === c && <span className="text-blue-500">{sortDir === "asc" ? "↑" : "↓"}</span>}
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
                    ? (isFa ? "در حال واکشی داده‌ها..." : "Loading records...")
                    : (isFa ? "رکوردی مطابق با فیلتر فعلی یافت نشد." : "No matching records found.")}
                </td>
              </tr>
            ) : (
              rows.map((r, idx) => (
                <tr
                  key={idx}
                  onClick={() => onPointClick?.(firstClickCol, r[firstClickCol])}
                  className={`border-b transition hover:bg-blue-500/10 ${onPointClick ? "cursor-pointer" : ""} ${
                    idx % 2 === 1 ? "bg-slate-500/[0.03]" : ""
                  }`}
                  style={{ borderColor: activeThemeTokens.border }}
                >
                  {cols.map((c) => {
                    const v = r[c];
                    const isNum = typeof v === "number";
                    const isPinned = pinnedCols.includes(c);
                    return (
                      <td
                        key={c}
                        className={`${cellPad} whitespace-nowrap ${isNum ? "font-mono" : ""} ${
                          isPinned ? "sticky start-0 font-semibold" : ""
                        }`}
                        style={{
                          background: isPinned ? activeThemeTokens.card_bg : undefined,
                        }}
                        title={
                          isNum
                            ? formatBIExactTooltip(v, c.includes("pct") ? "percentage" : numFmt, decimals, unit)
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
                  return (
                    <td key={c} className={`${cellPad} whitespace-nowrap text-[10px] sm:text-[11px]`}>
                      {sf ? (
                        <div className="flex flex-col leading-tight">
                          <span>
                            {isFa ? "جمع:" : "Sum:"} {formatBIValue(sf.sum, numFmt, decimals, unit, abbreviate)}
                          </span>
                          <span className="opacity-70 font-normal">
                            {isFa ? "میانگین:" : "Avg:"} {formatBIValue(sf.avg, numFmt, 1, unit, abbreviate)}
                          </span>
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

      {/* Server-side Pagination Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]" style={{ color: "var(--bi-muted)" }}>
        <div className="flex items-center gap-2">
          <span>
            {isFa
              ? `نمایش ${rows.length} از ${totalRows.toLocaleString("fa-IR")} ردیف`
              : `Showing ${rows.length} of ${totalRows.toLocaleString()} rows`}
          </span>
          {activeResult.execution_ms !== undefined && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
              {activeResult.execution_ms} ms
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
