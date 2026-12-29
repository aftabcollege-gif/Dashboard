"use client";

import React, { useMemo, useState } from "react";
import type * as echarts from "echarts";
import {
  AlertTriangle,
  BarChart2,
  Database,
  HelpCircle,
  Lock,
  RefreshCw,
  Table2,
  TrendingUp,
} from "lucide-react";
import PerfEChart from "@/components/perf-eval/PerfEChart";
import { fmtFaNum, MetricCatalogEntry } from "@/lib/perfEval";

export type PerfChartKind = "bar" | "horizontal_bar" | "line" | "area" | "donut" | "table";

export interface SimpleSeriesSpec {
  key: string;
  label: string;
  color?: string;
}

interface Props {
  title: string;
  subtitle?: string;
  metricKey?: string;
  metricCatalog?: Record<string, MetricCatalogEntry>;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  lockedReason?: string | null;
  emptyReason?: string | null;
  lowSampleNote?: string | null;
  canViewRaw?: boolean;
  onDrillRaw?: () => void;
  /** Either pass raw rows + xKey + series for built-in chart-switcher, OR a custom echarts option + tableColumns */
  rows?: Record<string, any>[];
  xKey?: string;
  series?: SimpleSeriesSpec[];
  defaultChartType?: PerfChartKind;
  allowedChartTypes?: PerfChartKind[];
  customOption?: echarts.EChartsOption | null;
  height?: number;
  onItemClick?: (row: Record<string, any>) => void;
  extraHeader?: React.ReactNode;
  children?: React.ReactNode;
}

const CHART_TYPE_LABELS: Record<PerfChartKind, string> = {
  bar: "ستونی",
  horizontal_bar: "میله‌ای افقی",
  line: "خطی",
  area: "مساحتی",
  donut: "دونات",
  table: "جدول",
};

export default function PerfWidgetCard({
  title,
  subtitle,
  metricKey,
  metricCatalog,
  loading = false,
  error = null,
  onRetry,
  lockedReason = null,
  emptyReason = null,
  lowSampleNote = null,
  canViewRaw = false,
  onDrillRaw,
  rows,
  xKey = "label",
  series = [],
  defaultChartType = "bar",
  allowedChartTypes = ["bar", "horizontal_bar", "line", "area", "donut", "table"],
  customOption = null,
  height = 265,
  onItemClick,
  extraHeader,
  children,
}: Props) {
  const [chartType, setChartType] = useState<PerfChartKind>(defaultChartType);
  const [showFormula, setShowFormula] = useState(false);

  const metricInfo = metricKey && metricCatalog ? metricCatalog[metricKey] : undefined;
  const hasData = Boolean(children) || Boolean(customOption) || Boolean(rows && rows.length > 0);

  const builtOption = useMemo<echarts.EChartsOption | null>(() => {
    if (customOption && chartType === defaultChartType) return customOption;
    if (!rows || rows.length === 0 || chartType === "table") return null;

    const labels = rows.map((r) => String(r[xKey] ?? "نامشخص"));
    const primarySer = series[0] || { key: "value", label: "مقدار" };

    if (chartType === "donut") {
      return {
        tooltip: { trigger: "item" },
        legend: { bottom: 0, type: "scroll", textStyle: { fontSize: 11 } },
        series: [
          {
            name: primarySer.label,
            type: "pie",
            radius: ["44%", "70%"],
            center: ["50%", "44%"],
            itemStyle: { borderRadius: 6, borderWidth: 1, borderColor: "rgba(255,255,255,0.2)" },
            label: { show: rows.length <= 8, formatter: "{b}: {d}%", fontSize: 11 },
            data: rows.slice(0, 14).map((r) => ({
              name: String(r[xKey] ?? "نامشخص"),
              value: Number(r[primarySer.key] ?? 0),
            })),
          },
        ],
      };
    }

    if (chartType === "horizontal_bar") {
      const sliced = rows.slice(0, 14).reverse();
      return {
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        legend: series.length > 1 ? { top: 0, textStyle: { fontSize: 11 } } : undefined,
        grid: { top: series.length > 1 ? 30 : 12, bottom: 26, left: 130, right: 20 },
        xAxis: { type: "value", axisLabel: { fontSize: 10 } },
        yAxis: {
          type: "category",
          data: sliced.map((r) => String(r[xKey] ?? "نامشخص")),
          axisLabel: { fontSize: 10, width: 120, overflow: "truncate" },
        },
        series: series.map((s) => ({
          name: s.label,
          type: "bar",
          barMaxWidth: 20,
          itemStyle: { borderRadius: [0, 4, 4, 0], ...(s.color ? { color: s.color } : {}) },
          data: sliced.map((r) => Number(r[s.key] ?? 0)),
        })),
      };
    }

    const isLineLike = chartType === "line" || chartType === "area";
    return {
      tooltip: { trigger: "axis" },
      legend: series.length > 1 ? { top: 0, textStyle: { fontSize: 11 } } : undefined,
      grid: { top: series.length > 1 ? 32 : 16, bottom: labels.length > 6 ? 48 : 32, left: 46, right: 16 },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: { fontSize: 10, rotate: labels.length > 7 ? 24 : 0, interval: 0, overflow: "truncate", width: 85 },
      },
      yAxis: { type: "value", axisLabel: { fontSize: 10 } },
      series: series.map((s) => ({
        name: s.label,
        type: isLineLike ? "line" : "bar",
        smooth: isLineLike,
        barMaxWidth: 26,
        areaStyle: chartType === "area" ? { opacity: 0.2 } : undefined,
        itemStyle: !isLineLike ? { borderRadius: [4, 4, 0, 0], ...(s.color ? { color: s.color } : {}) } : s.color ? { color: s.color } : undefined,
        data: rows.map((r) => Number(r[s.key] ?? 0)),
      })),
    };
  }, [customOption, chartType, defaultChartType, rows, xKey, series]);

  return (
    <div className="bi-card p-4 flex flex-col gap-3 relative">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <h3 className="text-xs sm:text-sm font-bold">{title}</h3>
            {metricInfo && (
              <button
                type="button"
                onClick={() => setShowFormula((v) => !v)}
                className="p-1 rounded hover:bg-blue-500/10 text-blue-500 transition no-print"
                title="این عدد چطور محاسبه شده؟"
              >
                <HelpCircle className="w-3.5 h-3.5" />
              </button>
            )}
            {lowSampleNote && (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/15 text-amber-600 dark:text-amber-300">
                {lowSampleNote}
              </span>
            )}
          </div>
          {subtitle && (
            <p className="text-[11px] mt-0.5" style={{ color: "var(--bi-muted)" }}>
              {subtitle}
            </p>
          )}
        </div>

        <div className="flex items-center gap-1.5 flex-wrap no-print">
          {extraHeader}
          {rows && rows.length > 0 && allowedChartTypes.length > 1 && (
            <div className="flex items-center rounded-lg border p-0.5" style={{ borderColor: "var(--bi-border)" }}>
              {allowedChartTypes.map((ct) => {
                const active = chartType === ct;
                const Icon = ct === "table" ? Table2 : ct === "line" || ct === "area" ? TrendingUp : BarChart2;
                return (
                  <button
                    key={ct}
                    type="button"
                    onClick={() => setChartType(ct)}
                    title={`تبدیل به ${CHART_TYPE_LABELS[ct]}`}
                    className="px-1.5 py-1 rounded text-[10px] font-medium flex items-center gap-1 transition"
                    style={{
                      background: active ? "var(--bi-primary)" : "transparent",
                      color: active ? "#fff" : "var(--bi-muted)",
                    }}
                  >
                    <Icon className="w-3 h-3" />
                    <span className="hidden sm:inline">{CHART_TYPE_LABELS[ct]}</span>
                  </button>
                );
              })}
            </div>
          )}
          {canViewRaw && onDrillRaw && (
            <button
              type="button"
              onClick={onDrillRaw}
              className="px-2 py-1 rounded-lg border text-[10px] font-semibold hover:opacity-80 flex items-center gap-1"
              style={{ borderColor: "var(--bi-border)" }}
              title="مشاهده رکوردهای پشتیبان (Drill-to-Records)"
            >
              <Database className="w-3 h-3 text-blue-500" />
              <span>جزئیات</span>
            </button>
          )}
        </div>
      </div>

      {/* Formula Info Popover */}
      {showFormula && metricInfo && (
        <div
          className="p-3 rounded-lg border text-[11px] space-y-1 bg-blue-500/5"
          style={{ borderColor: "rgba(37,99,235,0.3)" }}
        >
          <div className="flex items-center justify-between">
            <span className="font-bold text-blue-600 dark:text-blue-300">
              {metricInfo.title_fa} (نسخه {metricInfo.version})
            </span>
            <button type="button" onClick={() => setShowFormula(false)} className="text-xs opacity-60 hover:opacity-100">
              بستن
            </button>
          </div>
          <div>
            <strong>فرمول:</strong> {metricInfo.formula_fa}
          </div>
          <div>
            <strong>مخرج کسر / شرط نمونه:</strong> {metricInfo.denominator_fa}
          </div>
          <div>
            <strong>دامنه اعمال:</strong> {metricInfo.scope_fa}
          </div>
        </div>
      )}

      {/* 6 Standard Widget States */}
      {loading ? (
        <div className="animate-pulse space-y-2 py-6">
          <div className="h-4 rounded bg-slate-400/15 w-2/3" />
          <div className="h-40 rounded bg-slate-400/10 w-full" />
        </div>
      ) : lockedReason ? (
        <div className="py-10 px-4 text-center space-y-2 rounded-lg border border-dashed" style={{ borderColor: "var(--bi-border)" }}>
          <Lock className="w-6 h-6 mx-auto text-amber-500" />
          <div className="text-xs font-semibold">حالت محافظت از محرمانگی / دسترسی</div>
          <p className="text-[11px] max-w-md mx-auto" style={{ color: "var(--bi-muted)" }}>
            {lockedReason}
          </p>
        </div>
      ) : error ? (
        <div className="py-8 px-4 text-center space-y-2 rounded-lg border border-red-500/30 bg-red-500/5">
          <AlertTriangle className="w-6 h-6 mx-auto text-red-500" />
          <div className="text-xs font-semibold text-red-500">{error}</div>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="px-3 py-1 rounded-lg border text-xs font-medium inline-flex items-center gap-1"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <RefreshCw className="w-3 h-3" />
              تلاش مجدد
            </button>
          )}
        </div>
      ) : !hasData ? (
        <div className="py-10 px-4 text-center space-y-1.5 rounded-lg border border-dashed" style={{ borderColor: "var(--bi-border)" }}>
          <div className="text-xs font-semibold" style={{ color: "var(--bi-muted)" }}>
            داده‌ای برای نمایش وجود ندارد
          </div>
          <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
            {emptyReason || "در این بازه زمانی یا با فیلترهای انتخابی فعلی رکوردی یافت نشد."}
          </p>
        </div>
      ) : children ? (
        <div>{children}</div>
      ) : chartType === "table" && rows ? (
        <div className="overflow-x-auto max-h-72">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                <th className="text-start py-2 px-2">عنوان</th>
                {series.map((s) => (
                  <th key={s.key} className="text-start py-2 px-2">
                    {s.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, idx) => (
                <tr
                  key={idx}
                  onClick={() => onItemClick && onItemClick(r)}
                  className={`border-b ${onItemClick ? "cursor-pointer hover:bg-blue-500/5" : ""}`}
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <td className="py-1.5 px-2 font-medium">{String(r[xKey] ?? "—")}</td>
                  {series.map((s) => (
                    <td key={s.key} className="py-1.5 px-2 font-mono">
                      {typeof r[s.key] === "number" ? fmtFaNum(r[s.key], Number.isInteger(r[s.key]) ? 0 : 1) : String(r[s.key] ?? "—")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <PerfEChart
          option={builtOption}
          height={height}
          onPointClick={(p) => {
            if (!onItemClick || !rows) return;
            const idx = typeof p.dataIndex === "number" ? p.dataIndex : -1;
            if (chartType === "horizontal_bar") {
              const sliced = rows.slice(0, 14).reverse();
              if (idx >= 0 && sliced[idx]) onItemClick(sliced[idx]);
            } else if (idx >= 0 && rows[idx]) {
              onItemClick(rows[idx]);
            }
          }}
        />
      )}
    </div>
  );
}
