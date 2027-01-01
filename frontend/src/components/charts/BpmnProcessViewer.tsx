"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Calendar,
  CheckCircle2,
  Clock,
  Database,
  Download,
  FileImage,
  Filter,
  Flame,
  GitBranch,
  Inbox,
  Layers,
  Loader2,
  Maximize2,
  Move,
  PenTool,
  RotateCcw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Undo2,
  UserCheck,
  Users,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { apiFetch, getCsrfCookie, getStoredToken } from "@/lib/api";
import {
  getDemoCreatedDashboards,
  getDemoUploadedDatasets,
  isDemoPreviewMode,
} from "@/lib/demoStore";
import {
  BpmnAssigneeSummary,
  BpmnCartableItem,
  BpmnEdge,
  BpmnHeatmapMetric,
  BpmnNode,
  BpmnStepMetrics,
  BpmnWidgetConfig,
  computeBpmnAnalytics,
  normalizeBpmnText,
} from "@/lib/bpmnParser";
import { useBi } from "@/lib/context";
import type {
  BpmnAnalyticsPayload,
  BpmnProcessSchematicRegion,
  BpmnProcessSchematicSummary,
  BpmnProcessSummary,
} from "@/types/bi";

interface Props {
  columns: string[];
  rows: Record<string, any>[];
  styleConfig?: Record<string, any>;
  vizConfig?: Record<string, any>;
  visualSpec?: Record<string, any>;
  onPointClick?: (field: string, value: any) => void;
  widgetId?: string;
  datasetId?: string;
  datasetFields?: { field_name: string; display_name?: string; data_type?: string }[];
  publicShareToken?: string;
  activeFilters?: any[];
  crossFilters?: any[];
  bpmnAnalytics?: BpmnAnalyticsPayload;
  onProcessSelect?: (processName: string) => void;
  onFieldMappingOverride?: (overrides: Record<string, string | null>) => void;
  onBpmnMappingSaved?: (savedConfig: Record<string, any>) => void;
}

const EMPTY_OBJ: Record<string, any> = {};
const EMPTY_ARR: any[] = [];

interface MonthlyUsagePoint {
  period?: string;
  period_key?: string;
  label?: string;
  period_label?: string;
  total_count: number;
  pending_count: number;
  completed_count: number;
  avg_wait_hours: number;
  overdue_count: number;
}

interface MonthlyUsageMeta {
  mode: "date_column" | "month_column";
  date_col: string | null;
  month_col: string | null;
  year_col: string | null;
  calendar: string;
  detected_calendar: string;
}

interface ServerDrillPayload {
  step_name: string;
  process_name: string | null;
  available_columns: string[];
  step_summary: Record<string, any>;
  timeline?: {
    period: string;
    total_count: number;
    pending_count: number;
    avg_wait_hours: number;
    overdue_count: number;
  }[];
  step_monthly_usage?:
    | MonthlyUsagePoint[]
    | {
        mode?: "date_column" | "month_column";
        date_column?: string | null;
        month_column?: string | null;
        year_column?: string | null;
        calendar?: string;
        buckets?: MonthlyUsagePoint[];
      };
  step_monthly_usage_meta?: MonthlyUsageMeta;
  assignees: {
    assigneeName: string;
    assigneeRole: string;
    pendingCount: number;
    totalCount: number;
    avgWaitHours: number;
    maxWaitHours: number;
    overdueCount: number;
  }[];
  items: BpmnCartableItem[];
  total_items: number;
  limit: number;
  offset: number;
}

function getHeatPalette(ratio: number, isDark: boolean): {
  stroke: string;
  fill: string;
  glow: string;
  badgeBg: string;
  badgeText: string;
} {
  if (ratio >= 0.78) {
    return {
      stroke: "#ef4444",
      fill: isDark ? "rgba(239, 68, 68, 0.24)" : "rgba(254, 226, 226, 0.92)",
      glow: "rgba(239, 68, 68, 0.52)",
      badgeBg: "rgba(239, 68, 68, 0.18)",
      badgeText: isDark ? "#fca5a5" : "#b91c1c",
    };
  }
  if (ratio >= 0.5) {
    return {
      stroke: "#f97316",
      fill: isDark ? "rgba(249, 115, 22, 0.20)" : "rgba(255, 237, 213, 0.92)",
      glow: "rgba(249, 115, 22, 0.42)",
      badgeBg: "rgba(249, 115, 22, 0.18)",
      badgeText: isDark ? "#fdba74" : "#c2410c",
    };
  }
  if (ratio >= 0.25) {
    return {
      stroke: "#f59e0b",
      fill: isDark ? "rgba(245, 158, 11, 0.18)" : "rgba(254, 243, 199, 0.92)",
      glow: "rgba(245, 158, 11, 0.32)",
      badgeBg: "rgba(245, 158, 11, 0.18)",
      badgeText: isDark ? "#fcd34d" : "#b45309",
    };
  }
  return {
    stroke: "#10b981",
    fill: isDark ? "rgba(16, 185, 129, 0.15)" : "rgba(209, 250, 229, 0.88)",
    glow: "rgba(16, 185, 129, 0.24)",
    badgeBg: "rgba(16, 185, 129, 0.16)",
    badgeText: isDark ? "#6ee7b7" : "#047857",
  };
}

function formatWaitDuration(hours: number, isFa: boolean): string {
  const h = Number(hours) || 0;
  if (h >= 24) {
    const days = Math.floor(h / 24);
    const rem = Math.round((h % 24) * 10) / 10;
    if (isFa) {
      return rem > 0
        ? `${h.toLocaleString("fa-IR")} ساعت (${days} روز و ${rem} س)`
        : `${h.toLocaleString("fa-IR")} ساعت (${days} روز)`;
    }
    return `${h.toFixed(1)}h (${days}d ${rem}h)`;
  }
  return isFa ? `${h.toLocaleString("fa-IR")} ساعت` : `${h.toFixed(1)}h`;
}

function getEdgePath(src: BpmnNode, dst: BpmnNode): { path: string; midX: number; midY: number } {
  if (src.id === dst.id) {
    const cx = src.x + src.width / 2;
    const topY = src.y;
    return {
      path: `M ${cx - 18} ${topY} C ${cx - 42} ${topY - 58}, ${cx + 42} ${topY - 58}, ${cx + 18} ${topY}`,
      midX: cx,
      midY: topY - 48,
    };
  }
  const sx = src.x + src.width;
  const sy = src.y + src.height / 2;
  const tx = dst.x;
  const ty = dst.y + dst.height / 2;

  if (tx < src.x + 10) {
    const sBotX = src.x + src.width / 2;
    const sBotY = src.y + src.height;
    const tBotX = dst.x + dst.width / 2;
    const tBotY = dst.y + dst.height;
    const loopY = Math.max(sBotY, tBotY) + 46;
    return {
      path: `M ${sBotX} ${sBotY} C ${sBotX} ${loopY}, ${tBotX} ${loopY}, ${tBotX} ${tBotY}`,
      midX: (sBotX + tBotX) / 2,
      midY: loopY - 8,
    };
  }

  if (Math.abs(ty - sy) > 70 && Math.abs(tx - sx) < 90) {
    const sBotX = src.x + src.width / 2;
    const sBotY = src.y + src.height;
    const tTopX = dst.x + dst.width / 2;
    const tTopY = dst.y;
    const midY = (sBotY + tTopY) / 2;
    return {
      path: `M ${sBotX} ${sBotY} C ${sBotX} ${midY}, ${tTopX} ${midY}, ${tTopX} ${tTopY}`,
      midX: (sBotX + tTopX) / 2,
      midY,
    };
  }

  const dx = Math.max(40, Math.abs(tx - sx) * 0.48);
  return {
    path: `M ${sx} ${sy} C ${sx + dx} ${sy}, ${tx - dx} ${ty}, ${tx} ${ty}`,
    midX: (sx + tx) / 2,
    midY: (sy + ty) / 2 - 8,
  };
}

function StepMonthlyUsageChart({
  data,
  isFa,
  isDark,
  tokens,
}: {
  data: MonthlyUsagePoint[];
  isFa: boolean;
  isDark: boolean;
  tokens: any;
}) {
  const chartDivRef = useRef<HTMLDivElement | null>(null);
  const instRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = chartDivRef.current;
    if (!el) return;
    if (!instRef.current) {
      instRef.current = echarts.init(el);
    }
    const ch = instRef.current;

    const labels = data.map((d) => d.period_label || d.label || d.period_key || d.period || "");
    const totalVals = data.map((d) => d.total_count);
    const pendingVals = data.map((d) => d.pending_count);
    const waitVals = data.map((d) => d.avg_wait_hours);

    ch.setOption({
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: tokens.card_bg,
        borderColor: tokens.border,
        textStyle: { color: tokens.text, fontFamily: "Vazirmatn, Inter, sans-serif", fontSize: 11 },
      },
      legend: {
        top: 0,
        textStyle: { color: tokens.muted_text, fontFamily: "Vazirmatn, Inter, sans-serif", fontSize: 10 },
        data: isFa
          ? ["تعداد کل استفاده", "مانده در گردش", "میانگین انتظار (ساعت)"]
          : ["Total Usage", "Pending", "Avg Wait (hrs)"],
      },
      grid: { top: 28, right: 42, bottom: 26, left: 42 },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: {
          color: tokens.muted_text,
          fontSize: 10,
          fontFamily: "Vazirmatn, Inter, sans-serif",
          rotate: labels.length > 8 ? 22 : 0,
        },
        axisLine: { lineStyle: { color: tokens.border } },
      },
      yAxis: [
        {
          type: "value",
          name: isFa ? "تعداد" : "Count",
          nameTextStyle: { color: tokens.muted_text, fontSize: 9 },
          axisLabel: { color: tokens.muted_text, fontSize: 10 },
          splitLine: { lineStyle: { color: tokens.border, opacity: 0.45 } },
        },
        {
          type: "value",
          name: isFa ? "ساعت" : "Hrs",
          nameTextStyle: { color: "#f59e0b", fontSize: 9 },
          axisLabel: { color: "#f59e0b", fontSize: 10 },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: isFa ? "تعداد کل استفاده" : "Total Usage",
          type: "bar",
          barMaxWidth: 26,
          itemStyle: { color: tokens.primary || "#2563eb", borderRadius: [4, 4, 0, 0] },
          data: totalVals,
        },
        {
          name: isFa ? "مانده در گردش" : "Pending",
          type: "bar",
          barMaxWidth: 16,
          itemStyle: { color: "#10b981", borderRadius: [4, 4, 0, 0] },
          data: pendingVals,
        },
        {
          name: isFa ? "میانگین انتظار (ساعت)" : "Avg Wait (hrs)",
          type: "line",
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 6,
          itemStyle: { color: "#f59e0b" },
          lineStyle: { width: 2.2, color: "#f59e0b" },
          data: waitVals,
        },
      ],
    });

    const ro = new ResizeObserver(() => {
      try {
        instRef.current?.resize();
      } catch {
        // ignore
      }
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, [data, isFa, isDark, tokens]);

  useEffect(() => {
    return () => {
      instRef.current?.dispose();
      instRef.current = null;
    };
  }, []);

  return <div ref={chartDivRef} className="w-full h-44" />;
}

export default function BpmnProcessViewer({
  columns,
  rows,
  styleConfig = EMPTY_OBJ,
  vizConfig = EMPTY_OBJ,
  visualSpec = EMPTY_OBJ,
  onPointClick,
  widgetId,
  datasetId,
  datasetFields = EMPTY_ARR,
  publicShareToken,
  activeFilters = EMPTY_ARR,
  crossFilters = EMPTY_ARR,
  bpmnAnalytics,
  onProcessSelect,
  onFieldMappingOverride,
  onBpmnMappingSaved,
}: Props) {
  const { locale, activeThemeMode, activeThemeTokens, showToast } = useBi();
  const isFa = locale === "fa";
  const isDark = activeThemeMode === "dark";

  const [localFieldOverrides, setLocalFieldOverrides] = useState<Record<string, string | null>>({});
  const [savingWidgetMapping, setSavingWidgetMapping] = useState<boolean>(false);
  const [mappingSaveFeedback, setMappingSaveFeedback] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [showMapper, setShowMapper] = useState<boolean>(false);
  const [showFormulaPanel, setShowFormulaPanel] = useState<boolean>(false);
  const [dragMode, setDragMode] = useState<boolean>(false);
  const [customPositions, setCustomPositions] = useState<Record<string, { x: number; y: number }>>({});
  const [positionHistory, setPositionHistory] = useState<Record<string, { x: number; y: number }>[]>([]);
  const [layoutDirty, setLayoutDirty] = useState<boolean>(false);
  const [savingLayout, setSavingLayout] = useState<boolean>(false);
  const [exportingDrill, setExportingDrill] = useState<boolean>(false);
  const [openingStudio, setOpeningStudio] = useState<boolean>(false);
  const [highlightedObjectId, setHighlightedObjectId] = useState<string>("");
  const [highlightedPathSteps, setHighlightedPathSteps] = useState<string[]>([]);
  const [loadingObjectPath, setLoadingObjectPath] = useState<boolean>(false);
  const [selectedTransition, setSelectedTransition] = useState<BpmnEdge | null>(null);

  // Explicit Level 1 vs Level 2 toggle for single-process datasets too
  const [forceOverviewLevel, setForceOverviewLevel] = useState<boolean>(false);

  // Element-local hover tooltip anchors (Level 1 process card, Level 2 BPMN node or image hotspot)
  const level1ContainerRef = useRef<HTMLDivElement | null>(null);
  const [hoveredProcessCard, setHoveredProcessCard] = useState<{
    proc: BpmnProcessSummary;
    x: number;
    y: number;
  } | null>(null);

  const canvasContainerRef = useRef<HTMLDivElement | null>(null);
  const [hoveredAnchor, setHoveredAnchor] = useState<{
    stepId: string;
    clientX: number;
    clientY: number;
  } | null>(null);

  // Authenticated blob URL cache for preserved image overlay diagrams
  const [overlayImageBlobUrl, setOverlayImageBlobUrl] = useState<string>("");

  // Bottleneck formula editor state
  const [ruleName, setRuleName] = useState<string>("فرمول سفارشی گلوگاه");
  const [ruleThreshold, setRuleThreshold] = useState<number>(60);
  const [ruleWeights, setRuleWeights] = useState<Record<string, number>>({
    avg_wait: 0.3,
    max_wait: 0.15,
    pending_count: 0.2,
    overdue_ratio: 0.2,
    rework_rate: 0.1,
    volume_share: 0.05,
  });
  const [savingRule, setSavingRule] = useState<boolean>(false);

  const dragStateRef = useRef<{
    nodeId: string;
    startClientX: number;
    startClientY: number;
    origX: number;
    origY: number;
    moved: boolean;
  } | null>(null);
  const suppressClickRef = useRef<boolean>(false);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const rawSavedBpmnSig = useMemo(
    () =>
      JSON.stringify({
        v: visualSpec?.bpmn_config || null,
        z: vizConfig?.bpmn_config || null,
        s: styleConfig?.bpmn_config || null,
      }),
    [visualSpec, vizConfig, styleConfig]
  );

  const rawSavedBpmnConfig: BpmnWidgetConfig = useMemo(
    () => ({
      ...(visualSpec?.bpmn_config || {}),
      ...(vizConfig?.bpmn_config || {}),
      ...(styleConfig?.bpmn_config || {}),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rawSavedBpmnSig]
  );

  // Level 3 Monthly Usage Chart interactive selector state (initializes from saved widget config)
  const [usageMode, setUsageMode] = useState<"date_column" | "month_column">(
    rawSavedBpmnConfig.usage_mode === "month_column" ? "month_column" : "date_column"
  );
  const [usageDateCol, setUsageDateCol] = useState<string>(rawSavedBpmnConfig.usage_date_col || "");
  const [usageMonthCol, setUsageMonthCol] = useState<string>(rawSavedBpmnConfig.usage_month_col || "");
  const [usageYearCol, setUsageYearCol] = useState<string>(rawSavedBpmnConfig.usage_year_col || "");
  const [usageCalendar, setUsageCalendar] = useState<"auto" | "jalali" | "gregorian">(
    (rawSavedBpmnConfig.usage_calendar as any) || "auto"
  );

  const processes = bpmnAnalytics?.processes || [];
  const activeProcess = bpmnAnalytics?.active_process || null;

  // Determine active schematic for Level 2 from shared dataset bindings
  const activeSchematic: BpmnProcessSchematicSummary | null = useMemo(() => {
    const cleanProc = normalizeBpmnText(activeProcess || "");
    if (cleanProc) {
      const fromProc = processes.find((p) => normalizeBpmnText(p.process_name) === cleanProc)?.schematic;
      if (fromProc) return fromProc;
      const fromList = (bpmnAnalytics?.schematics || []).find(
        (s) =>
          normalizeBpmnText(s.source_process_name || "") === cleanProc ||
          normalizeBpmnText(s.name || "") === cleanProc
      );
      if (fromList) return fromList;
    }
    if (processes.length === 1 && processes[0]?.schematic) {
      return processes[0].schematic;
    }
    if ((bpmnAnalytics?.schematics || []).length === 1 && !activeProcess) {
      return bpmnAnalytics!.schematics![0];
    }
    return null;
  }, [activeProcess, processes, bpmnAnalytics?.schematics]);

  // Effective merged config: respects saved/override field mappings AND shared schematic BPMN XML when active
  const bpmnConfig: BpmnWidgetConfig = useMemo(() => {
    const base: BpmnWidgetConfig = { ...rawSavedBpmnConfig };
    if (
      activeSchematic &&
      activeSchematic.schematic_mode !== "image_overlay" &&
      activeSchematic.bpmn_xml
    ) {
      base.bpmn_xml = activeSchematic.bpmn_xml;
      delete base.nodes;
      delete base.edges;
    }
    for (const [k, v] of Object.entries(localFieldOverrides)) {
      if (v === "__NONE__" || v === "" || v === null) {
        (base as any)[k] = undefined;
      } else if (v) {
        (base as any)[k] = v;
      }
    }
    return base;
  }, [rawSavedBpmnConfig, activeSchematic, localFieldOverrides]);

  const [heatmapEnabled, setHeatmapEnabled] = useState<boolean>(
    bpmnConfig.heatmap_enabled ?? vizConfig.heatmap_enabled ?? true
  );
  const [heatmapMetric, setHeatmapMetric] = useState<BpmnHeatmapMetric>(
    bpmnConfig.heatmap_metric || "avg_wait"
  );
  const [zoom, setZoom] = useState<number>(1);
  const [hoveredStepId, setHoveredStepId] = useState<string | null>(null);
  const [selectedStepKey, setSelectedStepKey] = useState<string | null>(null);
  const [selectedAssignee, setSelectedAssignee] = useState<string | null>(null);
  const [showAllStatusesInDrill, setShowAllStatusesInDrill] = useState<boolean>(false);
  const [drillSearch, setDrillSearch] = useState<string>("");
  const [drillOffset, setDrillOffset] = useState<number>(0);

  const [serverDrill, setServerDrill] = useState<ServerDrillPayload | null>(null);
  const [drillLoading, setDrillLoading] = useState<boolean>(false);
  const [drillError, setDrillError] = useState<string | null>(null);
  const [drillRetryTick, setDrillRetryTick] = useState<number>(0);

  const analytics = useMemo(
    () => computeBpmnAnalytics(rows || [], columns || [], bpmnConfig, heatmapMetric, bpmnAnalytics),
    [rows, columns, bpmnConfig, heatmapMetric, bpmnAnalytics]
  );

  const { graph: rawGraph, stepMap, minMetricValue, maxMetricValue, totalPendingRequests, overallAvgWaitHours, bottleneckStep, mapping } =
    analytics;

  // Fetch authenticated blob URL whenever activeSchematic is image_overlay
  useEffect(() => {
    let active = true;
    let objUrl = "";
    if (!activeSchematic || activeSchematic.schematic_mode !== "image_overlay" || !activeSchematic.image_url) {
      setOverlayImageBlobUrl("");
      return;
    }
    const fetchUrl = activeSchematic.image_url.startsWith("/api/v1")
      ? activeSchematic.image_url
      : `/api/v1${activeSchematic.image_url}`;
    const headers: Record<string, string> = {};
    const tok = getStoredToken();
    if (tok) headers["Authorization"] = `Bearer ${tok}`;
    fetch(fetchUrl, { credentials: "include", headers })
      .then((res) => (res.ok ? res.blob() : Promise.reject(new Error("Image load failed"))))
      .then((blob) => {
        if (!active) return;
        objUrl = URL.createObjectURL(blob);
        setOverlayImageBlobUrl(objUrl);
      })
      .catch(() => {
        if (active) setOverlayImageBlobUrl("");
      });
    return () => {
      active = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [activeSchematic?.image_url, activeSchematic?.schematic_mode, activeSchematic?.updated_at]);

  // Hydrate saved drag-and-drop coordinates & active rule from backend payload
  useEffect(() => {
    if (bpmnAnalytics?.saved_layout?.node_positions) {
      setCustomPositions(bpmnAnalytics.saved_layout.node_positions);
      setLayoutDirty(false);
    } else {
      setCustomPositions({});
      setLayoutDirty(false);
    }
    if (bpmnAnalytics?.active_rule) {
      setRuleName(bpmnAnalytics.active_rule.name || "فرمول سفارشی گلوگاه");
      setRuleThreshold(Number(bpmnAnalytics.active_rule.threshold_score || 60));
      const w = bpmnAnalytics.active_rule.formula_json?.weights;
      if (w && typeof w === "object") {
        setRuleWeights((prev) => ({ ...prev, ...w }));
      }
    }
  }, [bpmnAnalytics?.saved_layout, bpmnAnalytics?.active_rule, bpmnAnalytics?.active_process]);

  const availableCols = useMemo(() => {
    const merged: string[] = [];
    const seen = new Set<string>();
    const add = (col: any) => {
      const s = String(col || "").trim();
      if (s && !seen.has(s)) {
        seen.add(s);
        merged.push(s);
      }
    };
    (bpmnAnalytics?.available_columns || []).forEach(add);
    (bpmnAnalytics?.available_columns_meta || []).forEach((m: any) => add(typeof m === "string" ? m : m?.field_name ?? m?.name));
    (columns || []).forEach(add);
    (datasetFields || []).forEach((f) => add(f?.field_name));
    if (rows && rows.length > 0 && rows[0] && typeof rows[0] === "object") {
      Object.keys(rows[0]).forEach(add);
    }
    return merged;
  }, [bpmnAnalytics?.available_columns, bpmnAnalytics?.available_columns_meta, columns, datasetFields, rows]);

  const availableColsMeta = useMemo(() => {
    const byName = new Map<string, { field_name: string; display_name: string; data_type: string }>();
    const upsert = (fname: string, dname?: string, dtype?: string) => {
      const cleanName = String(fname || "").trim();
      if (!cleanName) return;
      const existing = byName.get(cleanName);
      const cleanLabel = String(dname || "").trim();
      if (!existing) {
        byName.set(cleanName, {
          field_name: cleanName,
          display_name: cleanLabel || cleanName,
          data_type: String(dtype || "text"),
        });
      } else {
        if (cleanLabel && existing.display_name === existing.field_name) {
          existing.display_name = cleanLabel;
        }
        if (dtype && existing.data_type === "text") {
          existing.data_type = String(dtype);
        }
      }
    };
    for (const m of (bpmnAnalytics?.available_columns_meta || []) as any[]) {
      if (typeof m === "string") {
        upsert(m, m, "text");
      } else if (m && typeof m === "object") {
        const fname = String(m.field_name ?? m.name ?? "").trim();
        const dname = String(m.display_name ?? m.label ?? fname).trim();
        const dtype = String(m.data_type ?? m.type ?? "text");
        upsert(fname, dname, dtype);
      }
    }
    for (const df of datasetFields || []) {
      if (df?.field_name) upsert(df.field_name, df.display_name || df.field_name, df.data_type || "text");
    }
    for (const c of availableCols) {
      upsert(c, c, "text");
    }
    return Array.from(byName.values());
  }, [bpmnAnalytics?.available_columns_meta, datasetFields, availableCols]);

  // Auto-seed Level 3 usage date/month column defaults once when columns become available
  useEffect(() => {
    if (!usageDateCol) {
      const preferred =
        rawSavedBpmnConfig.usage_date_col ||
        bpmnAnalytics?.mapping?.entered_at_field ||
        mapping.entered_at_field ||
        availableCols.find((c) => /date|time|تاریخ|ورود|created|timestamp/i.test(c)) ||
        "";
      if (preferred) setUsageDateCol(preferred);
    }
    if (!usageMonthCol) {
      const mPref =
        rawSavedBpmnConfig.usage_month_col ||
        availableCols.find((c) => /\bmonth\b|ماه/i.test(c)) ||
        "";
      if (mPref) setUsageMonthCol(mPref);
    }
    if (!usageYearCol) {
      const yPref =
        rawSavedBpmnConfig.usage_year_col ||
        availableCols.find((c) => /\byear\b|سال/i.test(c)) ||
        "";
      if (yPref) setUsageYearCol(yPref);
    }
  }, [availableCols, bpmnAnalytics?.mapping?.entered_at_field, mapping.entered_at_field, rawSavedBpmnConfig]);

  const graph = useMemo(() => {
    if (!customPositions || Object.keys(customPositions).length === 0) return rawGraph;
    return {
      ...rawGraph,
      nodes: rawGraph.nodes.map((n) => {
        const p = customPositions[n.id] || customPositions[n.stepKey];
        return p ? { ...n, x: p.x, y: p.y } : n;
      }),
    };
  }, [rawGraph, customPositions]);

  // Build normalized step lookup for image overlay regions
  const stepMetricsByNormKey = useMemo(() => {
    const m = new Map<string, BpmnStepMetrics>();
    for (const st of Object.values(stepMap)) {
      m.set(normalizeBpmnText(st.stepKey), st);
      m.set(normalizeBpmnText(st.stepLabel), st);
    }
    for (const ss of bpmnAnalytics?.step_summary || []) {
      const nk = normalizeBpmnText(ss.step_name);
      if (!m.has(nk)) {
        m.set(nk, {
          stepKey: ss.step_name,
          stepLabel: ss.step_name,
          pendingCount: ss.pending_count,
          completedCount: ss.completed_count,
          unknownStatusCount: ss.unknown_status_count ?? 0,
          totalCount: ss.total_count,
          objectCount: ss.object_count ?? ss.total_count,
          avgWaitHours: ss.avg_wait_hours,
          medianWaitHours: ss.median_wait_hours ?? null,
          p90WaitHours: ss.p90_wait_hours ?? null,
          p95WaitHours: ss.p95_wait_hours ?? null,
          minWaitHours: ss.min_wait_hours ?? 0,
          maxWaitHours: ss.max_wait_hours,
          sumWaitHours: ss.sum_wait_hours ?? null,
          standardAvg: ss.standard_avg ?? null,
          stdDevPct: ss.std_dev_pct ?? null,
          slaHours: ss.sla_hours ?? null,
          overdueCount: ss.overdue_count,
          slaBreachPct: ss.sla_breach_pct ?? null,
          reworkCount: ss.rework_count ?? 0,
          reworkRate: ss.rework_rate ?? 0,
          revisitCount: ss.revisit_count ?? 0,
          backtrackCount: ss.backtrack_count ?? 0,
          selfLoopCount: ss.self_loop_count ?? 0,
          assigneeCount: ss.assignee_count ?? 0,
          bottleneckScore: ss.bottleneck_score ?? 0,
          bottleneckCategories: ss.bottleneck_categories,
          flowSharePct: ss.flow_share_pct ?? 0,
          matchedRule: ss.matched_rule,
          severity: ss.severity,
          heatRatio: ss.is_bottleneck ? 0.9 : Math.min(1, (ss.bottleneck_score ?? 25) / 100),
          isBottleneck: Boolean(ss.is_bottleneck),
          items: [],
          pendingItems: [],
          assignees: [],
        });
      }
    }
    return m;
  }, [stepMap, bpmnAnalytics?.step_summary]);

  const handleSaveWidgetMapping = async () => {
    if (!widgetId || publicShareToken) return;
    setSavingWidgetMapping(true);
    setMappingSaveFeedback(null);
    try {
      const cfgMapping: BpmnWidgetConfig = { ...(mapping as BpmnWidgetConfig), ...(bpmnAnalytics?.mapping || {}) };
      const payload: Record<string, any> = {
        process_field: localFieldOverrides.process_field !== undefined ? localFieldOverrides.process_field : cfgMapping.process_field || null,
        step_field: localFieldOverrides.step_field !== undefined ? localFieldOverrides.step_field : cfgMapping.step_field || null,
        wait_field: localFieldOverrides.wait_field !== undefined ? localFieldOverrides.wait_field : cfgMapping.wait_field || null,
        entered_at_field: localFieldOverrides.entered_at_field !== undefined ? localFieldOverrides.entered_at_field : cfgMapping.entered_at_field || null,
        exited_at_field: localFieldOverrides.exited_at_field !== undefined ? localFieldOverrides.exited_at_field : cfgMapping.exited_at_field || null,
        request_id_field: localFieldOverrides.request_id_field !== undefined ? localFieldOverrides.request_id_field : cfgMapping.request_id_field || null,
        row_id_field: localFieldOverrides.row_id_field !== undefined ? localFieldOverrides.row_id_field : cfgMapping.row_id_field || null,
        request_title_field: localFieldOverrides.request_title_field !== undefined ? localFieldOverrides.request_title_field : cfgMapping.request_title_field || null,
        status_field: localFieldOverrides.status_field !== undefined ? localFieldOverrides.status_field : cfgMapping.status_field || null,
        sla_field: localFieldOverrides.sla_field !== undefined ? localFieldOverrides.sla_field : cfgMapping.sla_field || null,
        assignee_field: localFieldOverrides.assignee_field !== undefined ? localFieldOverrides.assignee_field : cfgMapping.assignee_field || null,
        assignee_role_field: localFieldOverrides.assignee_role_field !== undefined ? localFieldOverrides.assignee_role_field : cfgMapping.assignee_role_field || null,
        department_field: localFieldOverrides.department_field !== undefined ? localFieldOverrides.department_field : cfgMapping.department_field || null,
        deputy_field: localFieldOverrides.deputy_field !== undefined ? localFieldOverrides.deputy_field : cfgMapping.deputy_field || null,
        heatmap_enabled: heatmapEnabled,
        heatmap_metric: heatmapMetric,
        usage_mode: usageMode,
        usage_date_col: usageDateCol || null,
        usage_month_col: usageMonthCol || null,
        usage_year_col: usageYearCol || null,
        usage_calendar: usageCalendar,
      };
      // Convert explicit "__NONE__" sentinel cleanly to null
      for (const k of Object.keys(payload)) {
        if (payload[k] === "__NONE__" || payload[k] === "") payload[k] = null;
      }

      const res = await apiFetch<{ bpmn_config: Record<string, any> }>(`/dashboards/widgets/${widgetId}/bpmn-mapping`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      if (onBpmnMappingSaved) {
        await Promise.resolve(onBpmnMappingSaved(res.bpmn_config || payload));
      }
      setLocalFieldOverrides({});
      setMappingSaveFeedback({
        type: "ok",
        text: isFa ? "نگاشت ویجت به صورت دائمی ذخیره شد و پس از رفرش صفحه حفظ می‌ماند." : "Widget BPMN mapping saved permanently.",
      });
      showToast(isFa ? "نگاشت ویجت با موفقیت ذخیره شد" : "Widget mapping saved");
    } catch (err: any) {
      const msg = err?.message || (isFa ? "خطا در ذخیره نگاشت ویجت" : "Failed to save widget mapping");
      setMappingSaveFeedback({ type: "err", text: msg });
      showToast(msg);
    } finally {
      setSavingWidgetMapping(false);
    }
  };

  const handleOpenInStudio = async () => {
    setOpeningStudio(true);
    try {
      if (activeSchematic?.process_id && activeSchematic.schematic_mode !== "image_overlay" && datasetId) {
        window.location.href = `/process-studio?processId=${encodeURIComponent(activeSchematic.process_id)}&datasetId=${encodeURIComponent(datasetId)}&processName=${encodeURIComponent(activeProcess || activeSchematic.source_process_name || "")}`;
        return;
      }
      if (datasetId && (activeProcess || graph.processName)) {
        const res = await apiFetch<{ process: { id: string } }>("/processes/bind-schematic", {
          method: "POST",
          body: JSON.stringify({
            dataset_id: datasetId,
            source_process_name: activeProcess || graph.processName,
            process_name: activeProcess || graph.processName,
            schematic_mode: "bpmn_xml",
            bpmn_xml: bpmnConfig.bpmn_xml || undefined,
          }),
        });
        if (res?.process?.id) {
          window.location.href = `/process-studio?processId=${encodeURIComponent(res.process.id)}&datasetId=${encodeURIComponent(datasetId)}&processName=${encodeURIComponent(activeProcess || graph.processName)}`;
          return;
        }
      }
      const res = await apiFetch<{ process: { id: string } }>("/processes/import-from-graph", {
        method: "POST",
        body: JSON.stringify({
          name: graph.processName || (isFa ? "فرآیند استخراج‌شده از داشبورد" : "Imported Dashboard Process"),
          bpmn_xml: bpmnConfig.bpmn_xml || undefined,
          nodes: graph.nodes.map((n) => ({
            id: n.id,
            label: n.label,
            type: n.type === "task" ? "userTask" : n.type,
            x: n.x,
            y: n.y,
          })),
          flows: graph.edges.map((e) => ({
            source: e.source,
            target: e.target,
            label: e.label || "",
          })),
          linked_dataset_id: datasetId || undefined,
          column_mapping: {
            activity: mapping.step_field,
            case_id: mapping.request_id_field || "request_id",
            wait_hours: mapping.wait_field || "wait_hours",
            sla_hours: mapping.sla_field || "sla_hours",
            actor: mapping.assignee_field || "assignee_name",
            status: mapping.status_field || "status",
          },
        }),
      });
      if (typeof window !== "undefined" && res?.process?.id) {
        window.location.href = `/process-studio?processId=${encodeURIComponent(res.process.id)}`;
      }
    } catch (err: any) {
      showToast(err?.message || (isFa ? "خطا در ارسال مدل به استودیو BPMN" : "Failed to open in BPMN Studio"));
    } finally {
      setOpeningStudio(false);
    }
  };

  const pushLayoutSnapshot = () => {
    setPositionHistory((prev) => [...prev.slice(-14), { ...customPositions }]);
  };

  const handleUndoLayout = () => {
    setPositionHistory((prev) => {
      if (prev.length === 0) return prev;
      const last = prev[prev.length - 1];
      setCustomPositions(last);
      setLayoutDirty(true);
      return prev.slice(0, -1);
    });
  };

  const handleHighlightObjectPath = async (rawObjId: string) => {
    const clean = rawObjId.trim();
    setHighlightedObjectId(clean);
    if (!clean) {
      setHighlightedPathSteps([]);
      return;
    }
    if (datasetId && !publicShareToken) {
      setLoadingObjectPath(true);
      try {
        const res = await apiFetch<any>(
          `/process-intelligence/datasets/${datasetId}/cases/${encodeURIComponent(clean)}`
        );
        const evSteps = (res?.events || []).map((e: any) => String(e.activity || "")).filter(Boolean);
        if (evSteps.length > 0) {
          setHighlightedPathSteps(evSteps);
          return;
        }
      } catch {
        // fallback to sampled rows
      } finally {
        setLoadingObjectPath(false);
      }
    }
    const localSteps = (rows || [])
      .filter((r) => normalizeBpmnText(r[mapping.request_id_field]) === normalizeBpmnText(clean))
      .map((r) => String(r[mapping.step_field] || ""))
      .filter(Boolean);
    setHighlightedPathSteps(localSteps);
    if (localSteps.length === 0) {
      showToast(isFa ? `مسیری برای شناسه «${clean}» یافت نشد` : `No path found for ${clean}`);
    }
  };

  const handleSaveLayout = async (reset: boolean = false) => {
    if (!datasetId) return;
    if (reset) pushLayoutSnapshot();
    setSavingLayout(true);
    try {
      await apiFetch("/process-intelligence/bpmn-layout", {
        method: "PUT",
        body: JSON.stringify({
          dataset_id: datasetId,
          widget_id: widgetId || null,
          process_name: bpmnAnalytics?.active_process || null,
          node_positions: reset ? {} : customPositions,
          zoom,
          reset,
        }),
      });
      if (reset) setCustomPositions({});
      setLayoutDirty(false);
      showToast(reset ? (isFa ? "چیدمان به حالت خودکار بازنشانی شد" : "Layout reset") : (isFa ? "چیدمان BPMN ذخیره شد" : "BPMN layout saved"));
    } catch (err: any) {
      showToast(err.message || "Error saving layout");
    } finally {
      setSavingLayout(false);
    }
  };

  const handleSaveBottleneckRule = async () => {
    if (!datasetId) return;
    setSavingRule(true);
    try {
      await apiFetch(`/process-intelligence/datasets/${datasetId}/bottleneck-rules`, {
        method: "POST",
        body: JSON.stringify({
          name: ruleName,
          process_name: bpmnAnalytics?.active_process || null,
          weights: ruleWeights,
          threshold_score: ruleThreshold,
          severity: "high",
          is_active: true,
        }),
      });
      showToast(isFa ? "فرمول تشخیص گلوگاه ذخیره شد و در تحلیل بعدی اعمال می‌شود" : "Bottleneck formula saved");
      setShowFormulaPanel(false);
      if (onProcessSelect && bpmnAnalytics?.active_process) {
        onProcessSelect(bpmnAnalytics.active_process);
      } else if (onProcessSelect) {
        onProcessSelect("__ALL__");
      }
    } catch (err: any) {
      showToast(err.message || "Error saving rule");
    } finally {
      setSavingRule(false);
    }
  };

  const handleExportDrillExcel = async () => {
    if (!widgetId || !activeStepMetrics) return;
    setExportingDrill(true);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      const tok = getStoredToken();
      if (tok) headers["Authorization"] = `Bearer ${tok}`;
      const csrf = getCsrfCookie();
      if (csrf) headers["X-CSRF-Token"] = csrf;
      const cleanOverrides: Record<string, string> = {};
      for (const [k, v] of Object.entries(localFieldOverrides)) {
        if (v) cleanOverrides[k] = v;
      }
      const payload: Record<string, any> = {
        step_name: activeStepMetrics.stepKey,
        process_name: bpmnAnalytics?.active_process || null,
        assignee_name: selectedAssignee,
        pending_only: !showAllStatusesInDrill && (activeStepMetrics.pendingCount ?? 0) > 0,
        search: drillSearch.trim() || null,
        limit: 500,
        offset: 0,
        active_filters: activeFilters,
        cross_filters: crossFilters,
        field_overrides: Object.keys(cleanOverrides).length > 0 ? cleanOverrides : null,
      };
      if (isDemoPreviewMode()) {
        const uploaded = getDemoUploadedDatasets();
        if (uploaded.length > 0) {
          payload.demo_uploaded_datasets = uploaded.map((u) => ({
            ...u,
            is_uploaded_excel: true,
            rows: (u.rows || []).slice(0, 5000),
          }));
        }
        const customDashes = getDemoCreatedDashboards();
        if (customDashes.length > 0) {
          payload.demo_context = { custom_dashboards: customDashes };
        }
      }
      const res = await fetch(`/api/v1/dashboards/widgets/${widgetId}/bpmn-drill/export`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        let errDetail = `Export failed (${res.status})`;
        try {
          const j = await res.json();
          if (j?.detail) errDetail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
        } catch {
          // ignore
        }
        throw new Error(errDetail);
      }
      const ct = (res.headers.get("content-type") || "").toLowerCase();
      const ext = ct.includes("text/csv") ? "csv" : "xlsx";
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `bpmn_cartable_${activeStepMetrics.stepKey}.${ext}`;
      a.click();
      URL.revokeObjectURL(url);
      showToast(isFa ? "فایل کارتابل دانلود شد" : "Export downloaded");
    } catch (err: any) {
      showToast(err.message || "Export failed");
    } finally {
      setExportingDrill(false);
    }
  };

  const filtersKey = useMemo(() => JSON.stringify(activeFilters || []), [activeFilters]);
  const crossFiltersKey = useMemo(() => JSON.stringify(crossFilters || []), [crossFilters]);
  const fieldOverridesKey = useMemo(() => JSON.stringify(localFieldOverrides || {}), [localFieldOverrides]);

  // Fetch live SQL cartable + dual-mode step_monthly_usage drill-down
  useEffect(() => {
    if (!selectedStepKey || !widgetId) {
      setServerDrill(null);
      setDrillError(null);
      return;
    }
    const stepMeta = stepMetricsByNormKey.get(normalizeBpmnText(selectedStepKey)) || stepMap[selectedStepKey];
    const targetStepName = stepMeta?.stepKey || selectedStepKey;
    const cleanOverrides: Record<string, string> = {};
    for (const [k, v] of Object.entries(localFieldOverrides)) {
      if (v) cleanOverrides[k] = v;
    }
    let cancelled = false;
    setDrillLoading(true);
    setDrillError(null);
    const endpoint = publicShareToken
      ? `/dashboards/public/${publicShareToken}/widgets/${widgetId}/bpmn-drill`
      : `/dashboards/widgets/${widgetId}/bpmn-drill`;

    apiFetch<ServerDrillPayload>(endpoint, {
      method: "POST",
      body: JSON.stringify({
        step_name: targetStepName,
        process_name: bpmnAnalytics?.active_process || null,
        assignee_name: selectedAssignee,
        pending_only: !showAllStatusesInDrill && (stepMeta?.pendingCount ?? 0) > 0,
        search: drillSearch.trim() || null,
        limit: 80,
        offset: drillOffset,
        active_filters: activeFilters,
        cross_filters: crossFilters,
        field_overrides: Object.keys(cleanOverrides).length > 0 ? cleanOverrides : null,
        usage_mode: usageMode,
        usage_date_col: usageDateCol || null,
        usage_month_col: usageMonthCol || null,
        usage_year_col: usageYearCol || null,
        usage_calendar: usageCalendar,
      }),
    })
      .then((res) => {
        if (cancelled) return;
        setServerDrill(res);
        setDrillError(null);
        if (res && res.total_items > 0 && drillOffset >= res.total_items) {
          const safeLim = Math.max(1, res.limit || 80);
          const lastValidOffset = Math.max(0, Math.floor((res.total_items - 1) / safeLim) * safeLim);
          if (lastValidOffset !== drillOffset) setDrillOffset(lastValidOffset);
        }
      })
      .catch((err: any) => {
        if (cancelled) return;
        const errMsg =
          err?.message ||
          (isFa ? "خطا در بارگذاری جزئیات گام" : "Failed to load step drill details");
        setDrillError(errMsg);
        if (drillOffset === 0) setServerDrill(null);
      })
      .finally(() => {
        if (!cancelled) setDrillLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [
    selectedStepKey,
    widgetId,
    publicShareToken,
    bpmnAnalytics?.active_process,
    selectedAssignee,
    showAllStatusesInDrill,
    drillSearch,
    drillOffset,
    filtersKey,
    crossFiltersKey,
    fieldOverridesKey,
    drillRetryTick,
    usageMode,
    usageDateCol,
    usageMonthCol,
    usageYearCol,
    usageCalendar,
  ]);

  const bounds = useMemo(() => {
    if (graph.nodes.length === 0) return { minX: 0, minY: 0, width: 900, height: 340 };
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const n of graph.nodes) {
      minX = Math.min(minX, n.x);
      minY = Math.min(minY, n.y);
      maxX = Math.max(maxX, n.x + n.width);
      maxY = Math.max(maxY, n.y + n.height);
    }
    return {
      minX: Math.max(-40, minX - 36),
      minY: Math.max(-30, minY - 36),
      width: Math.max(540, maxX - minX + 90),
      height: Math.max(280, maxY - minY + 110),
    };
  }, [graph.nodes]);

  const activeStepMetrics: BpmnStepMetrics | null = selectedStepKey
    ? stepMap[selectedStepKey] || stepMetricsByNormKey.get(normalizeBpmnText(selectedStepKey)) || null
    : null;
  const hoveredStepMetrics: BpmnStepMetrics | null = hoveredStepId
    ? stepMap[hoveredStepId] || stepMetricsByNormKey.get(normalizeBpmnText(hoveredStepId)) || null
    : null;

  // Compute clamped element-local tooltip positions above any early return (Rules of Hooks)
  const computedCanvasTooltipPos = useMemo(() => {
    if (!hoveredAnchor || !canvasContainerRef.current) return null;
    const rect = canvasContainerRef.current.getBoundingClientRect();
    const tooltipW = 278;
    const tooltipH = 235;
    const relX = hoveredAnchor.clientX - rect.left;
    const relY = hoveredAnchor.clientY - rect.top;
    // Prefer placing slightly to the right/bottom of cursor, clamped strictly inside the container bounds
    let left = relX + 14;
    if (left + tooltipW > rect.width - 8) {
      left = Math.max(8, relX - tooltipW - 14);
    }
    left = Math.max(8, Math.min(left, Math.max(8, rect.width - tooltipW - 8)));
    let top = relY - 20;
    if (top + tooltipH > rect.height - 8) {
      top = Math.max(8, rect.height - tooltipH - 8);
    }
    top = Math.max(8, top);
    return { left, top };
  }, [hoveredAnchor]);

  const computedLevel1TooltipPos = useMemo(() => {
    if (!hoveredProcessCard || !level1ContainerRef.current) return null;
    const rect = level1ContainerRef.current.getBoundingClientRect();
    const tooltipW = 260;
    const tooltipH = 185;
    const relX = hoveredProcessCard.x - rect.left;
    const relY = hoveredProcessCard.y - rect.top;
    let left = relX + 14;
    if (left + tooltipW > rect.width - 8) left = Math.max(8, relX - tooltipW - 14);
    left = Math.max(8, Math.min(left, Math.max(8, rect.width - tooltipW - 8)));
    let top = relY + 10;
    if (top + tooltipH > rect.height - 8) top = Math.max(8, rect.height - tooltipH - 8);
    top = Math.max(8, top);
    return { left, top };
  }, [hoveredProcessCard]);

  const renderFieldMapperPanel = () => {
    if (!showMapper) return null;
    const fields: { key: keyof BpmnWidgetConfig; labelFa: string; labelEn: string }[] = [
      { key: "process_field", labelFa: "نام فرآیند", labelEn: "Process Name" },
      { key: "request_id_field", labelFa: "شناسه شیء / پرونده", labelEn: "Object / Case ID" },
      { key: "row_id_field", labelFa: "شناسه ترتیب رویداد (id)", labelEn: "Event Order ID" },
      { key: "step_field", labelFa: "گام / مرحله", labelEn: "Step / Activity" },
      { key: "entered_at_field", labelFa: "تاریخ ورود", labelEn: "Entered At" },
      { key: "exited_at_field", labelFa: "تاریخ خروج", labelEn: "Exited At" },
      { key: "wait_field", labelFa: "مدت انتظار واقعی", labelEn: "Actual Wait" },
      { key: "sla_field", labelFa: "زمان استاندارد / SLA", labelEn: "Standard / SLA" },
      { key: "status_field", labelFa: "وضعیت (خاتمه/درگردش)", labelEn: "Status" },
      { key: "assignee_field", labelFa: "فرد اقدام‌کننده", labelEn: "Person" },
      { key: "assignee_role_field", labelFa: "سمت / پست", labelEn: "Post / Role" },
      { key: "department_field", labelFa: "اداره / واحد", labelEn: "Office" },
      { key: "deputy_field", labelFa: "معاونت", labelEn: "Deputy" },
    ];
    return (
      <div
        className="p-2.5 rounded-lg border space-y-2 shrink-0"
        style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-bold text-[11px]">
            {isFa ? "نگاشت ستون‌های این ویجت (مستقل و قابل ذخیره دائمی)" : "Widget BPMN Column Mapping (Persistent)"}
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            {mappingSaveFeedback && (
              <span
                className={`text-[10px] font-semibold ${
                  mappingSaveFeedback.type === "ok" ? "text-emerald-600 dark:text-emerald-400" : "text-red-500"
                }`}
              >
                {mappingSaveFeedback.text}
              </span>
            )}
            {Object.keys(localFieldOverrides).length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setLocalFieldOverrides({});
                  setMappingSaveFeedback(null);
                  if (onFieldMappingOverride) onFieldMappingOverride({});
                }}
                className="px-2 py-1 rounded-md border text-[10px] font-semibold hover:bg-amber-500/10"
                style={{ borderColor: activeThemeTokens.border }}
              >
                {isFa ? "بازنشانی" : "Reset"}
              </button>
            )}
            {widgetId && !publicShareToken && (
              <button
                type="button"
                disabled={savingWidgetMapping}
                onClick={handleSaveWidgetMapping}
                className="px-2.5 py-1 rounded-md bg-emerald-600 text-white text-[10px] font-bold flex items-center gap-1 hover:bg-emerald-700 disabled:opacity-50"
              >
                {savingWidgetMapping ? <Loader2 className="w-3 h-3 animate-spin" /> : <Save className="w-3 h-3" />}
                {isFa ? "ذخیره دائمی نگاشت این ویجت" : "Save Mapping Permanently"}
              </button>
            )}
          </div>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          {fields.map((f) => {
            const ov = localFieldOverrides[f.key];
            const srvVal = (bpmnAnalytics?.mapping as any)?.[f.key];
            const val = ov !== undefined ? (ov === "__NONE__" || ov === null ? "" : ov) : ((srvVal ?? (mapping as any)[f.key] ?? "") as string);
            return (
              <label key={f.key} className="block space-y-1 text-[10px]">
                <span className="font-semibold block" style={{ color: activeThemeTokens.muted_text }}>
                  {isFa ? f.labelFa : f.labelEn}
                </span>
                <select
                  value={val}
                  onChange={(e) => {
                    const nextVal = e.target.value ? e.target.value : "__NONE__";
                    const next = { ...localFieldOverrides, [f.key]: nextVal };
                    setLocalFieldOverrides(next);
                    setMappingSaveFeedback(null);
                    if (onFieldMappingOverride) onFieldMappingOverride(next);
                  }}
                  className="w-full px-2 py-1 rounded border text-[11px]"
                  style={{
                    background: activeThemeTokens.card_bg,
                    color: activeThemeTokens.text,
                    borderColor: activeThemeTokens.border,
                  }}
                >
                  <option value="">{isFa ? "— بدون نگاشت (حذف) —" : "— None / Clear —"}</option>
                  {availableColsMeta.map((c) => (
                    <option key={c.field_name} value={c.field_name}>
                      {c.display_name !== c.field_name ? `${c.display_name} (${c.field_name})` : c.field_name}
                    </option>
                  ))}
                </select>
              </label>
            );
          })}
        </div>
      </div>
    );
  };

  const hasAnyData = (rows && rows.length > 0) || (bpmnAnalytics?.step_summary && bpmnAnalytics.step_summary.length > 0) || processes.length > 0;
  if (!hasAnyData) {
    return (
      <div
        dir={isFa ? "rtl" : "ltr"}
        className="h-full flex flex-col gap-2 overflow-y-auto text-xs p-2"
        style={{ color: activeThemeTokens.muted_text }}
      >
        {availableColsMeta.length > 0 && (
          <div className="flex items-center justify-end shrink-0">
            <button
              type="button"
              onClick={() => setShowMapper((s) => !s)}
              className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold ${
                showMapper ? "bg-blue-500/15 border-blue-500/50 text-blue-500" : ""
              }`}
              style={showMapper ? undefined : { borderColor: activeThemeTokens.border, color: activeThemeTokens.text }}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              {isFa ? "تنظیم ستون‌ها" : "Columns"}
            </button>
          </div>
        )}
        {renderFieldMapperPanel()}
        <div className="flex-1 flex flex-col items-center justify-center text-center p-4">
          <Inbox className="w-7 h-7 mb-2 opacity-50" />
          <p className="font-semibold">
            {isFa ? "هیچ ردیف فرآیندی با فیلترهای فعلی یا نگاشت فعلی یافت نشد." : "No process events matched the active filters or column mapping."}
          </p>
        </div>
      </div>
    );
  }

  // ================================================================================
  // LEVEL 3: STEP DETAILS + INTERACTIVE MONTHLY USAGE CHART (DATE / MONTH MODES)
  // ================================================================================
  if (activeStepMetrics) {
    const serverAssignees: BpmnAssigneeSummary[] =
      serverDrill?.assignees?.map((sa) => ({
        assigneeName: sa.assigneeName,
        assigneeRole: sa.assigneeRole || "",
        pendingCount: sa.pendingCount,
        totalCount: sa.totalCount,
        avgWaitHours: sa.avgWaitHours,
        maxWaitHours: sa.maxWaitHours,
        overdueCount: sa.overdueCount,
        items: [],
      })) || [];

    const effectiveAssignees =
      serverAssignees.length > 0 ? serverAssignees : activeStepMetrics.assignees;

    const baseList = showAllStatusesInDrill
      ? activeStepMetrics.items
      : activeStepMetrics.pendingItems.length > 0
      ? activeStepMetrics.pendingItems
      : activeStepMetrics.items;
    const qLow = drillSearch.trim().toLowerCase();
    const localFilteredList = baseList.filter((it) => {
      if (selectedAssignee && it.assigneeName !== selectedAssignee) return false;
      if (!qLow) return true;
      return (
        it.requestId.toLowerCase().includes(qLow) ||
        it.requestTitle.toLowerCase().includes(qLow) ||
        it.assigneeName.toLowerCase().includes(qLow) ||
        it.department.toLowerCase().includes(qLow)
      );
    });

    const pageLimit = serverDrill?.limit || 80;
    const displayedItems = serverDrill
      ? serverDrill.items
      : localFilteredList.slice(drillOffset, drillOffset + pageLimit);
    const totalDisplayedCount = serverDrill ? serverDrill.total_items : localFilteredList.length;

    const effSummary = {
      pendingCount: serverDrill?.step_summary?.pending_count ?? activeStepMetrics.pendingCount,
      completedCount: serverDrill?.step_summary?.completed_count ?? activeStepMetrics.completedCount,
      totalCount: serverDrill?.step_summary?.total_count ?? activeStepMetrics.totalCount,
      avgWaitHours: serverDrill?.step_summary?.avg_wait_hours ?? activeStepMetrics.avgWaitHours,
      maxWaitHours: serverDrill?.step_summary?.max_wait_hours ?? activeStepMetrics.maxWaitHours,
      slaHours: serverDrill?.step_summary?.sla_hours ?? activeStepMetrics.slaHours,
      overdueCount: serverDrill?.step_summary?.overdue_count ?? activeStepMetrics.overdueCount,
    };

    const rawMonthlyUsage = serverDrill?.step_monthly_usage;
    const monthlySeries: MonthlyUsagePoint[] = Array.isArray(rawMonthlyUsage)
      ? rawMonthlyUsage
      : Array.isArray(rawMonthlyUsage?.buckets)
      ? rawMonthlyUsage.buckets
      : [];
    const monthlyMeta: MonthlyUsageMeta | undefined =
      serverDrill?.step_monthly_usage_meta ||
      (!Array.isArray(rawMonthlyUsage) && rawMonthlyUsage
        ? {
            mode: rawMonthlyUsage.mode === "month_column" ? "month_column" : "date_column",
            date_col: rawMonthlyUsage.date_column ?? null,
            month_col: rawMonthlyUsage.month_column ?? null,
            year_col: rawMonthlyUsage.year_column ?? null,
            calendar: rawMonthlyUsage.calendar || usageCalendar,
            detected_calendar: rawMonthlyUsage.calendar || "gregorian",
          }
        : undefined);

    return (
      <div dir={isFa ? "rtl" : "ltr"} className="h-full flex flex-col gap-2 overflow-y-auto text-xs pe-0.5">
        {/* Level 3 Breadcrumb Header */}
        <div
          className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg border shrink-0"
          style={{
            borderColor: activeThemeTokens.border,
            backgroundColor: activeThemeTokens.surface,
          }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setSelectedStepKey(null);
                setSelectedAssignee(null);
                setDrillSearch("");
                setDrillOffset(0);
                setServerDrill(null);
                setDrillError(null);
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-bold text-white"
              style={{ backgroundColor: activeThemeTokens.primary }}
            >
              <ArrowRight className={`w-3.5 h-3.5 ${isFa ? "" : "rotate-180"}`} />
              {isFa ? "بازگشت به نقشه فرآیند" : "Back to Schematic"}
            </button>
            <div className="flex items-center gap-1.5 font-semibold text-[11px]">
              {processes.length > 1 && onProcessSelect && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedStepKey(null);
                      onProcessSelect("__ALL__");
                    }}
                    className="opacity-75 hover:underline"
                  >
                    {isFa ? "همه فرآیندها" : "All Processes"}
                  </button>
                  <span className="opacity-45">/</span>
                </>
              )}
              <button
                type="button"
                onClick={() => setSelectedStepKey(null)}
                className="opacity-75 hover:underline"
              >
                {activeProcess || graph.processName}
              </button>
              <span className="opacity-45">/</span>
              <span className="font-bold" style={{ color: activeThemeTokens.primary }}>
                {activeStepMetrics.stepLabel}
              </span>
              {activeStepMetrics.isBottleneck && (
                <span className="px-1.5 py-0.5 rounded bg-red-500/15 text-red-500 text-[10px] font-bold">
                  {isFa ? "گلوگاه" : "Bottleneck"}
                </span>
              )}
              {drillLoading && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-500" />}
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            {widgetId && !publicShareToken && (
              <button
                type="button"
                disabled={exportingDrill}
                onClick={handleExportDrillExcel}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-semibold text-emerald-500 border-emerald-500/40 hover:bg-emerald-500/10 disabled:opacity-50"
              >
                <Download className="w-3 h-3" />
                {exportingDrill ? "..." : isFa ? "خروجی اکسل" : "Excel"}
              </button>
            )}
            {availableCols.length > 0 && (
              <button
                type="button"
                onClick={() => setShowMapper((s) => !s)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold hover:bg-blue-500/10"
                style={{ borderColor: activeThemeTokens.border }}
              >
                <SlidersHorizontal className="w-3 h-3" />
                {isFa ? "ستون‌ها" : "Columns"}
              </button>
            )}
            {onPointClick && (
              <button
                type="button"
                onClick={() => onPointClick(mapping.step_field, activeStepMetrics.stepKey)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-semibold hover:bg-blue-500/10"
                style={{ borderColor: activeThemeTokens.border }}
              >
                <Filter className="w-3 h-3" />
                {isFa ? "فیلتر داشبورد" : "Cross-Filter"}
              </button>
            )}
          </div>
        </div>

        {renderFieldMapperPanel()}

        {/* Step KPI Summary Cards */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 shrink-0">
          <div className="p-2 rounded-lg border" style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}>
            <div className="text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
              {isFa ? "درخواست مانده در کارتابل" : "Pending in Cartable"}
            </div>
            <div className="text-sm font-bold mt-0.5">
              {effSummary.pendingCount.toLocaleString(isFa ? "fa-IR" : "en-US")}{" "}
              <span className="text-[10px] opacity-65">({isFa ? `کل: ${effSummary.totalCount.toLocaleString("fa-IR")}` : `Total: ${effSummary.totalCount}`})</span>
            </div>
          </div>
          <div className="p-2 rounded-lg border" style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}>
            <div className="text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
              {isFa ? "میانگین / میانه انتظار" : "Avg / Median Wait"}
            </div>
            <div className="text-sm font-bold mt-0.5 text-amber-500">
              {effSummary.avgWaitHours} {isFa ? "ساعت" : "hrs"}
              {serverDrill?.step_summary?.median_wait_hours !== undefined && (
                <span className="text-[10px] opacity-70 ms-1">
                  ({isFa ? "میانه:" : "Med:"} {serverDrill.step_summary.median_wait_hours})
                </span>
              )}
            </div>
          </div>
          <div className="p-2 rounded-lg border" style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}>
            <div className="text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
              {isFa ? "بیشترین / P95 انتظار" : "Max / P95 Wait"}
            </div>
            <div className="text-sm font-bold mt-0.5 text-red-500">
              {effSummary.maxWaitHours} {isFa ? "ساعت" : "hrs"}
              {serverDrill?.step_summary?.p95_wait_hours !== undefined && (
                <span className="text-[10px] opacity-70 ms-1">
                  (P95: {serverDrill.step_summary.p95_wait_hours})
                </span>
              )}
            </div>
          </div>
          <div className="p-2 rounded-lg border" style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}>
            <div className="text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
              {isFa ? "عبور از سقف SLA" : "SLA Overdue"}
            </div>
            <div className="text-sm font-bold mt-0.5">
              {effSummary.overdueCount.toLocaleString(isFa ? "fa-IR" : "en-US")}{" "}
              <span className="text-[10px] opacity-65">
                ({effSummary.slaHours != null ? `SLA: ${effSummary.slaHours}h` : isFa ? "بدون استاندارد" : "No SLA"}
                {serverDrill?.step_summary?.sla_breach_pct !== undefined && serverDrill?.step_summary?.sla_breach_pct !== null
                  ? ` · ${serverDrill.step_summary.sla_breach_pct}%`
                  : ""})
              </span>
            </div>
          </div>
        </div>

        {/* Dedicated Monthly Usage Chart with Date Column (Jalali/Gregorian) vs Month Column (+ Year) Selector */}
        <div className="p-2.5 rounded-lg border shrink-0 space-y-2" style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-bold text-[11px] flex items-center gap-1.5">
              <BarChart3 className="w-4 h-4 text-blue-500" />
              <span>{isFa ? `نمودار روند ماهانه استفاده از گام «${activeStepMetrics.stepLabel}»` : `Monthly Step Usage: ${activeStepMetrics.stepLabel}`}</span>
              {monthlyMeta?.detected_calendar && (
                <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-600 dark:text-sky-300 text-[9px] font-semibold">
                  {monthlyMeta.mode === "month_column"
                    ? isFa ? "ستون ماه" : "Month Column"
                    : monthlyMeta.detected_calendar === "jalali"
                    ? isFa ? "تاریخ شمسی (Jalali)" : "Jalali"
                    : isFa ? "تاریخ میلادی (Gregorian)" : "Gregorian"}
                </span>
              )}
            </div>

            {/* Dual-Mode Controls */}
            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
              <div className="flex rounded-md border overflow-hidden" style={{ borderColor: activeThemeTokens.border }}>
                <button
                  type="button"
                  onClick={() => setUsageMode("date_column")}
                  className="px-2 py-1 font-semibold flex items-center gap-1"
                  style={{
                    background: usageMode === "date_column" ? activeThemeTokens.primary : "transparent",
                    color: usageMode === "date_column" ? "#fff" : activeThemeTokens.text,
                  }}
                >
                  <Calendar className="w-3 h-3" />
                  {isFa ? "از ستون تاریخ" : "Date Col"}
                </button>
                <button
                  type="button"
                  onClick={() => setUsageMode("month_column")}
                  className="px-2 py-1 font-semibold"
                  style={{
                    background: usageMode === "month_column" ? activeThemeTokens.primary : "transparent",
                    color: usageMode === "month_column" ? "#fff" : activeThemeTokens.text,
                  }}
                >
                  {isFa ? "از ستون ماه" : "Month Col"}
                </button>
              </div>

              {usageMode === "date_column" ? (
                <>
                  <select
                    value={usageDateCol}
                    onChange={(e) => setUsageDateCol(e.target.value)}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: activeThemeTokens.border }}
                    title={isFa ? "انتخاب ستون تاریخ" : "Select Date Column"}
                  >
                    <option value="">{isFa ? "— ستون تاریخ —" : "— Date Column —"}</option>
                    {availableColsMeta.map((c) => (
                      <option key={c.field_name} value={c.field_name}>
                        {c.display_name !== c.field_name ? `${c.display_name} (${c.field_name})` : c.field_name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={usageCalendar}
                    onChange={(e) => setUsageCalendar(e.target.value as any)}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: activeThemeTokens.border }}
                  >
                    <option value="auto">{isFa ? "تقویم: تشخیص خودکار" : "Cal: Auto"}</option>
                    <option value="jalali">{isFa ? "شمسی (Jalali)" : "Jalali"}</option>
                    <option value="gregorian">{isFa ? "میلادی (Gregorian)" : "Gregorian"}</option>
                  </select>
                </>
              ) : (
                <>
                  <select
                    value={usageMonthCol}
                    onChange={(e) => setUsageMonthCol(e.target.value)}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: activeThemeTokens.border }}
                    title={isFa ? "انتخاب ستون ماه" : "Select Month Column"}
                  >
                    <option value="">{isFa ? "— ستون ماه —" : "— Month Column —"}</option>
                    {availableColsMeta.map((c) => (
                      <option key={c.field_name} value={c.field_name}>
                        {c.display_name !== c.field_name ? `${c.display_name} (${c.field_name})` : c.field_name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={usageYearCol}
                    onChange={(e) => setUsageYearCol(e.target.value)}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: activeThemeTokens.border }}
                    title={isFa ? "ستون سال (اختیاری)" : "Year Column (optional)"}
                  >
                    <option value="">{isFa ? "— سال (اختیاری) —" : "— Year (optional) —"}</option>
                    {availableColsMeta.map((c) => (
                      <option key={c.field_name} value={c.field_name}>
                        {c.display_name !== c.field_name ? `${c.display_name} (${c.field_name})` : c.field_name}
                      </option>
                    ))}
                  </select>
                </>
              )}
            </div>
          </div>

          {monthlySeries.length > 0 ? (
            <StepMonthlyUsageChart data={monthlySeries} isFa={isFa} isDark={isDark} tokens={activeThemeTokens} />
          ) : (
            <div className="py-5 text-center text-[11px] opacity-75">
              {drillLoading
                ? isFa ? "در حال محاسبه نمودار ماهانه از روی SQL..." : "Loading monthly chart..."
                : isFa
                ? "مقادیر معتبر تاریخ/ماه در ستون انتخاب‌شده یافت نشد. از بالای کادر، ستون تاریخ یا ستون ماه مناسب را انتخاب کنید."
                : "No valid date/month values found in selected column. Choose another Date or Month column above."}
            </div>
          )}
        </div>

        {/* Assignees Breakdown + Detailed Requests Table */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 min-h-[260px]">
          <div
            className="lg:col-span-5 rounded-lg border p-2.5 flex flex-col max-h-[340px]"
            style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
          >
            <div className="flex items-center justify-between mb-2 shrink-0">
              <div className="font-bold flex items-center gap-1.5 text-[11px]">
                <Users className="w-3.5 h-3.5 text-blue-500" />
                {isFa
                  ? `افراد دارای درخواست در کارتابل (${effectiveAssignees.length})`
                  : `Cartable Assignees (${effectiveAssignees.length})`}
              </div>
              {selectedAssignee && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedAssignee(null);
                    setDrillOffset(0);
                  }}
                  className="text-[10px] font-semibold underline"
                  style={{ color: activeThemeTokens.primary }}
                >
                  {isFa ? "نمایش همه افراد" : "Show All"}
                </button>
              )}
            </div>
            <div className="flex-1 overflow-y-auto space-y-1.5 pe-0.5">
              {effectiveAssignees.map((asgn) => {
                const isActive = selectedAssignee === asgn.assigneeName;
                return (
                  <button
                    key={asgn.assigneeName}
                    type="button"
                    onClick={() => {
                      setSelectedAssignee(isActive ? null : asgn.assigneeName);
                      setDrillOffset(0);
                    }}
                    className={`w-full text-start p-2 rounded-lg border transition flex items-center justify-between gap-2 ${
                      isActive ? "ring-2 ring-blue-500/60" : "hover:bg-blue-500/5"
                    }`}
                    style={{
                      borderColor: isActive ? activeThemeTokens.primary : activeThemeTokens.border,
                      backgroundColor: isActive ? "color-mix(in srgb, var(--bi-primary) 8%, transparent)" : "transparent",
                    }}
                  >
                    <div className="min-w-0">
                      <div className="font-bold flex items-center gap-1.5 truncate">
                        <UserCheck className="w-3.5 h-3.5 shrink-0 text-emerald-500" />
                        <span className="truncate">{asgn.assigneeName}</span>
                      </div>
                      {asgn.assigneeRole && (
                        <div className="text-[10px] truncate mt-0.5" style={{ color: activeThemeTokens.muted_text }}>
                          {asgn.assigneeRole}
                        </div>
                      )}
                    </div>
                    <div className="text-end shrink-0">
                      <div className="font-bold text-[11px]">
                        {(asgn.pendingCount > 0 ? asgn.pendingCount : asgn.totalCount).toLocaleString(isFa ? "fa-IR" : "en-US")}{" "}
                        {isFa ? "درخواست" : "req"}
                      </div>
                      <div className={`text-[10px] font-semibold ${asgn.avgWaitHours > (effSummary.slaHours ?? Infinity) ? "text-red-500" : "text-amber-500"}`}>
                        {isFa ? `میانگین ${asgn.avgWaitHours} س` : `Avg ${asgn.avgWaitHours}h`}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div
            className="lg:col-span-7 rounded-lg border p-2.5 flex flex-col max-h-[340px]"
            style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
          >
            <div className="flex flex-wrap items-center justify-between gap-1.5 mb-2 shrink-0">
              <div className="font-bold text-[11px] flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-amber-500" />
                {isFa ? "جزئیات درخواست‌ها و زمان انتظار" : "Pending Requests & Wait Time"}
              </div>
              <div className="flex items-center gap-1.5">
                {effSummary.completedCount > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowAllStatusesInDrill((s) => !s);
                      setDrillOffset(0);
                    }}
                    className="px-2 py-0.5 rounded border text-[10px] font-semibold"
                    style={{ borderColor: activeThemeTokens.border }}
                  >
                    {showAllStatusesInDrill
                      ? isFa ? "فقط مانده در کارتابل" : "Pending Only"
                      : isFa ? `نمایش کل (${effSummary.totalCount.toLocaleString("fa-IR")})` : `Show All (${effSummary.totalCount})`}
                  </button>
                )}
                <div className="relative">
                  <Search className="w-3 h-3 absolute top-1.5 start-2 opacity-50" />
                  <input
                    value={drillSearch}
                    onChange={(e) => {
                      setDrillSearch(e.target.value);
                      setDrillOffset(0);
                    }}
                    placeholder={isFa ? "جستجو..." : "Search..."}
                    className="ps-6 pe-2 py-0.5 rounded border text-[10px] bg-transparent w-28"
                    style={{ borderColor: activeThemeTokens.border }}
                  />
                </div>
              </div>
            </div>

            <div className="flex-1 overflow-auto">
              <table className="w-full text-[11px]">
                <thead>
                  <tr className="border-b text-[10px]" style={{ borderColor: activeThemeTokens.border, color: activeThemeTokens.muted_text }}>
                    <th className="py-1.5 px-2 text-start">{isFa ? "درخواست" : "Request"}</th>
                    <th className="py-1.5 px-2 text-start">{isFa ? "در کارتابل" : "Assignee"}</th>
                    <th className="py-1.5 px-2 text-start">{isFa ? "زمان انتظار" : "Wait Time"}</th>
                    <th className="py-1.5 px-2 text-start">{isFa ? "وضعیت" : "Status"}</th>
                  </tr>
                </thead>
                <tbody>
                  {displayedItems.map((it, i) => {
                    const slaPct = it.slaHours > 0 ? Math.min(200, Math.round((it.waitHours / it.slaHours) * 100)) : 0;
                    return (
                      <tr key={`${it.requestId}-${i}`} className="border-b last:border-0" style={{ borderColor: activeThemeTokens.border }}>
                        <td className="py-1.5 px-2">
                          <div className="flex items-center gap-1.5">
                            <span className="font-bold">{it.requestId}</span>
                            <button
                              type="button"
                              onClick={() => {
                                setSelectedStepKey(null);
                                handleHighlightObjectPath(it.requestId);
                              }}
                              className="px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 text-[9px] font-semibold hover:bg-cyan-500/25"
                            >
                              {isFa ? "مسیر" : "Path"}
                            </button>
                          </div>
                          {it.requestTitle && (
                            <div className="text-[10px] truncate max-w-[190px]" style={{ color: activeThemeTokens.muted_text }}>
                              {it.requestTitle}
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 px-2 whitespace-nowrap">
                          <div className="font-semibold">{it.assigneeName}</div>
                          {it.department && (
                            <div className="text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
                              {it.department}
                            </div>
                          )}
                        </td>
                        <td className="py-1.5 px-2 whitespace-nowrap">
                          <div className={`font-bold ${it.isOverdue ? "text-red-500" : "text-amber-500"}`}>
                            {formatWaitDuration(it.waitHours, isFa)}
                          </div>
                          <div className="w-24 h-1.5 rounded-full bg-slate-500/20 mt-1 overflow-hidden">
                            <div
                              className="h-full rounded-full"
                              style={{
                                width: `${Math.min(100, slaPct / 1.5)}%`,
                                backgroundColor: it.isOverdue ? "#ef4444" : slaPct > 75 ? "#f59e0b" : "#10b981",
                              }}
                            />
                          </div>
                        </td>
                        <td className="py-1.5 px-2 whitespace-nowrap">
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                              it.isOverdue
                                ? "bg-red-500/15 text-red-500"
                                : it.isPending
                                ? "bg-amber-500/15 text-amber-500"
                                : "bg-emerald-500/15 text-emerald-500"
                            }`}
                          >
                            {it.status}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                  {displayedItems.length === 0 && !drillLoading && (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-[11px]" style={{ color: activeThemeTokens.muted_text }}>
                        {isFa ? "موردی یافت نشد." : "No matching requests."}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {drillError && (
              <div className="mt-2 px-2.5 py-1.5 rounded-md border border-red-500/40 bg-red-500/10 text-red-500 flex items-center justify-between gap-2 text-[10px]">
                <span>{drillError}</span>
                <button
                  type="button"
                  onClick={() => setDrillRetryTick((t) => t + 1)}
                  className="px-2 py-0.5 rounded border border-red-500/40 font-semibold hover:bg-red-500/15 shrink-0"
                >
                  {isFa ? "تلاش مجدد" : "Retry"}
                </button>
              </div>
            )}

            {totalDisplayedCount > pageLimit && (
              <div className="flex items-center justify-between pt-2 border-t text-[10px]" style={{ borderColor: activeThemeTokens.border }}>
                <span>
                  {isFa
                    ? `نمایش ${drillOffset + 1} تا ${Math.min(drillOffset + pageLimit, totalDisplayedCount)} از ${totalDisplayedCount.toLocaleString("fa-IR")}`
                    : `${drillOffset + 1}-${Math.min(drillOffset + pageLimit, totalDisplayedCount)} of ${totalDisplayedCount}`}
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={drillLoading || drillOffset === 0}
                    onClick={() => setDrillOffset((o) => Math.max(0, o - pageLimit))}
                    className="px-2 py-0.5 rounded border disabled:opacity-40"
                    style={{ borderColor: activeThemeTokens.border }}
                  >
                    {isFa ? "قبلی" : "Prev"}
                  </button>
                  <button
                    type="button"
                    disabled={drillLoading || drillOffset + pageLimit >= totalDisplayedCount}
                    onClick={() => setDrillOffset((o) => o + pageLimit)}
                    className="px-2 py-0.5 rounded border disabled:opacity-40"
                    style={{ borderColor: activeThemeTokens.border }}
                  >
                    {isFa ? "بعدی" : "Next"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  // ================================================================================
  // LEVEL 1: ALL PROCESSES OVERVIEW (MULTI-PROCESS OR USER-REQUESTED OVERVIEW)
  // ================================================================================
  const showLevel1Overview =
    forceOverviewLevel || (processes.length > 1 && !activeProcess);

  if (showLevel1Overview) {
    return (
      <div
        ref={level1ContainerRef}
        dir={isFa ? "rtl" : "ltr"}
        className="h-full flex flex-col gap-2.5 overflow-hidden text-xs relative"
      >
        {/* Level 1 Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-bold text-[12px] flex items-center gap-1.5">
              <Layers className="w-4 h-4 text-blue-500" />
              {isFa
                ? `سطح ۱ — نمای کلی فرآیندهای سازمان (${processes.length.toLocaleString("fa-IR")} فرآیند)`
                : `Level 1 — All Processes Overview (${processes.length})`}
            </span>
            {bpmnAnalytics && bpmnAnalytics.total_source_rows > 0 && (
              <span className="px-2 py-0.5 rounded-md border text-[10px] font-semibold flex items-center gap-1 text-emerald-600 dark:text-emerald-400 border-emerald-500/30 bg-emerald-500/10">
                <Database className="w-3 h-3" />
                {bpmnAnalytics.active_source_rows.toLocaleString(isFa ? "fa-IR" : "en-US")} {isFa ? "رویداد (SQL)" : "events"}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            {availableCols.length > 0 && (
              <button
                type="button"
                onClick={() => setShowMapper((s) => !s)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold ${
                  showMapper ? "bg-blue-500/15 border-blue-500/50 text-blue-500" : ""
                }`}
                style={showMapper ? undefined : { borderColor: activeThemeTokens.border }}
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                {isFa ? "ستون‌ها" : "Columns"}
              </button>
            )}
            {forceOverviewLevel && (
              <button
                type="button"
                onClick={() => setForceOverviewLevel(false)}
                className="px-2.5 py-1 rounded-md text-white text-[11px] font-semibold"
                style={{ backgroundColor: activeThemeTokens.primary }}
              >
                {isFa ? "بازگشت به نقشه فرآیند" : "Back to Map"}
              </button>
            )}
          </div>
        </div>

        {renderFieldMapperPanel()}

        {/* Process Cards Grid */}
        <div className="flex-1 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2.5 pe-0.5 content-start">
          {processes.map((pr) => {
            const sch = pr.schematic;
            const schBadge = !sch
              ? { label: isFa ? "نقشه خودکار" : "Auto Map", cls: "bg-slate-500/15 text-slate-600 dark:text-slate-300" }
              : sch.schematic_mode === "image_overlay"
              ? { label: isFa ? "تصویر تعاملی" : "Image Map", cls: "bg-violet-500/15 text-violet-600 dark:text-violet-300" }
              : sch.schematic_mode === "xml_imported"
              ? { label: isFa ? "XML تبدیل‌شده" : "XML BPMN", cls: "bg-sky-500/15 text-sky-600 dark:text-sky-300" }
              : { label: isFa ? "مدل استودیو" : "Studio BPMN", cls: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300" };

            return (
              <button
                key={pr.process_name}
                type="button"
                onMouseEnter={(e) => setHoveredProcessCard({ proc: pr, x: e.clientX, y: e.clientY })}
                onMouseMove={(e) => setHoveredProcessCard({ proc: pr, x: e.clientX, y: e.clientY })}
                onMouseLeave={() => setHoveredProcessCard((cur) => (cur?.proc.process_name === pr.process_name ? null : cur))}
                onClick={() => {
                  setHoveredProcessCard(null);
                  setForceOverviewLevel(false);
                  if (onProcessSelect) onProcessSelect(pr.process_name);
                }}
                className="text-start p-3 rounded-xl border transition hover:border-blue-500 hover:shadow-md flex flex-col justify-between gap-2.5"
                style={{
                  borderColor: activeThemeTokens.border,
                  backgroundColor: activeThemeTokens.surface,
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="font-bold text-sm leading-snug line-clamp-2">{pr.process_name}</div>
                  <span className={`px-2 py-0.5 rounded-full text-[9px] font-bold shrink-0 ${schBadge.cls}`}>
                    {schBadge.label}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-1.5 text-[10px]">
                  <div className="p-1.5 rounded bg-slate-500/10">
                    <div className="opacity-70">{isFa ? "پرونده / رویداد" : "Cases / Events"}</div>
                    <div className="font-bold text-xs mt-0.5">
                      {(pr.object_count ?? pr.total_count).toLocaleString(isFa ? "fa-IR" : "en-US")} / {pr.total_count.toLocaleString(isFa ? "fa-IR" : "en-US")}
                    </div>
                  </div>
                  <div className="p-1.5 rounded bg-amber-500/10 text-amber-600 dark:text-amber-300">
                    <div className="opacity-80">{isFa ? "میانگین انتظار" : "Avg Wait"}</div>
                    <div className="font-bold text-xs mt-0.5">{pr.avg_wait_hours} {isFa ? "س" : "h"}</div>
                  </div>
                  <div className="p-1.5 rounded bg-blue-500/10 text-blue-600 dark:text-blue-300">
                    <div className="opacity-80">{isFa ? "گام / درگردش" : "Steps / Active"}</div>
                    <div className="font-bold text-xs mt-0.5">
                      {pr.step_count} · {pr.pending_count.toLocaleString(isFa ? "fa-IR" : "en-US")}
                    </div>
                  </div>
                </div>

                {pr.steps_preview && pr.steps_preview.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {pr.steps_preview.slice(0, 4).map((sp) => (
                      <span
                        key={sp.step_name}
                        className="px-1.5 py-0.5 rounded border text-[9px] truncate max-w-[140px]"
                        style={{ borderColor: activeThemeTokens.border }}
                      >
                        {sp.step_name} ({sp.avg_wait_hours}h)
                      </span>
                    ))}
                  </div>
                )}

                <div className="flex items-center justify-between text-[10px] pt-1 border-t" style={{ borderColor: activeThemeTokens.border }}>
                  <span style={{ color: activeThemeTokens.muted_text }}>
                    {pr.sla_breach_pct != null ? `SLA نقض: ${pr.sla_breach_pct}%` : `دوباره‌کاری: ${pr.rework_rate_pct ?? 0}%`}
                  </span>
                  <span className="font-bold text-blue-500">
                    {isFa ? "مشاهده نقشه فرآیند ←" : "Open Schematic →"}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* Viewport-clamped local hover tooltip for Level 1 process card */}
        {hoveredProcessCard && computedLevel1TooltipPos && (
          <div
            className="absolute z-20 p-2.5 rounded-xl border shadow-xl text-[11px] w-[260px] pointer-events-none"
            style={{
              left: `${computedLevel1TooltipPos.left}px`,
              top: `${computedLevel1TooltipPos.top}px`,
              backgroundColor: activeThemeTokens.card_bg,
              borderColor: activeThemeTokens.border,
              color: activeThemeTokens.text,
            }}
          >
            <div className="font-bold border-b pb-1 mb-1.5 truncate" style={{ borderColor: activeThemeTokens.border }}>
              {hoveredProcessCard.proc.process_name}
            </div>
            <div className="grid grid-cols-2 gap-1 text-[10px]">
              <div>{isFa ? "کل پرونده:" : "Objects:"} <b>{(hoveredProcessCard.proc.object_count ?? hoveredProcessCard.proc.total_count).toLocaleString(isFa ? "fa-IR" : "en-US")}</b></div>
              <div>{isFa ? "مانده درگردش:" : "Pending:"} <b>{hoveredProcessCard.proc.pending_count.toLocaleString(isFa ? "fa-IR" : "en-US")}</b></div>
              <div>{isFa ? "میانگین انتظار:" : "Avg Wait:"} <b>{hoveredProcessCard.proc.avg_wait_hours}h</b></div>
              <div>{isFa ? "حداکثر انتظار:" : "Max Wait:"} <b>{hoveredProcessCard.proc.max_wait_hours ?? "—"}h</b></div>
              <div>{isFa ? "نرخ دوباره‌کاری:" : "Rework:"} <b>{hoveredProcessCard.proc.rework_rate_pct ?? 0}%</b></div>
              <div>{isFa ? "نقض SLA:" : "SLA Breach:"} <b>{hoveredProcessCard.proc.sla_breach_pct != null ? `${hoveredProcessCard.proc.sla_breach_pct}%` : "—"}</b></div>
            </div>
            <div className="mt-1.5 pt-1 border-t text-[10px] text-blue-500 font-semibold" style={{ borderColor: activeThemeTokens.border }}>
              {isFa ? "برای ورود به سطح ۲ (نقشه شماتیک این فرآیند) کلیک کنید" : "Click to inspect process schematic (Level 2)"}
            </div>
          </div>
        )}
      </div>
    );
  }

  // ================================================================================
  // LEVEL 2: PROCESS SCHEMATIC (BPMN XML / AUTO-DISCOVERED OR PRESERVED IMAGE OVERLAY)
  // ================================================================================
  const isImageOverlayMode = Boolean(
    activeSchematic && activeSchematic.schematic_mode === "image_overlay" && activeSchematic.image_url
  );
  const imageRegions: BpmnProcessSchematicRegion[] = activeSchematic?.image_regions || [];

  return (
    <div dir={isFa ? "rtl" : "ltr"} className="h-full flex flex-col gap-2 overflow-hidden text-xs">
      {/* Level 2 Breadcrumb + Process Switcher Strip */}
      <div
        className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg border shrink-0"
        style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
      >
        <div className="flex flex-wrap items-center gap-1.5">
          {processes.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setForceOverviewLevel(processes.length === 1);
                if (processes.length > 1 && onProcessSelect) onProcessSelect("__ALL__");
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold text-white"
              style={{ backgroundColor: activeThemeTokens.primary }}
            >
              <ArrowRight className={`w-3 h-3 ${isFa ? "" : "rotate-180"}`} />
              {isFa ? "همه فرآیندها (سطح ۱)" : "All Processes"}
            </button>
          )}
          <span className="font-bold text-[11px] flex items-center gap-1">
            <GitBranch className="w-3.5 h-3.5 text-blue-500" />
            {activeProcess || graph.processName}
          </span>
          {activeSchematic ? (
            <span className="px-2 py-0.5 rounded-full text-[9px] font-bold bg-emerald-500/15 text-emerald-600 dark:text-emerald-300">
              {activeSchematic.schematic_mode === "image_overlay"
                ? isFa ? `تصویر اصلی BPMN (v${activeSchematic.active_version_number || 1})` : `Image Overlay v${activeSchematic.active_version_number || 1}`
                : activeSchematic.schematic_mode === "xml_imported"
                ? isFa ? `XML تبدیل‌شده به BPMN (v${activeSchematic.active_version_number || 1})` : `Imported XML v${activeSchematic.active_version_number || 1}`
                : isFa ? `مدل رسمی استودیو (v${activeSchematic.active_version_number || 1})` : `Studio BPMN v${activeSchematic.active_version_number || 1}`}
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded-full text-[9px] font-bold bg-slate-500/15 opacity-80">
              {isFa ? "نقشه خودکار از داده‌ها" : "Auto-Discovered Flow"}
            </span>
          )}
        </div>

        {processes.length > 1 && onProcessSelect && (
          <div className="flex items-center gap-1 overflow-x-auto max-w-full">
            {processes.slice(0, 8).map((pr) => {
              const isSel = normalizeBpmnText(activeProcess || "") === normalizeBpmnText(pr.process_name);
              return (
                <button
                  key={pr.process_name}
                  type="button"
                  onClick={() => {
                    setForceOverviewLevel(false);
                    onProcessSelect(pr.process_name);
                  }}
                  className={`px-2 py-0.5 rounded text-[10px] font-semibold border shrink-0 ${
                    isSel ? "text-white" : "hover:bg-blue-500/10"
                  }`}
                  style={
                    isSel
                      ? { backgroundColor: activeThemeTokens.primary, borderColor: activeThemeTokens.primary }
                      : { borderColor: activeThemeTokens.border }
                  }
                >
                  {pr.process_name}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Top Interactive Controls & KPI Summary Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {bpmnAnalytics && bpmnAnalytics.total_source_rows > 0 && (
            <span className="px-2 py-1 rounded-md border font-semibold flex items-center gap-1 text-emerald-600 dark:text-emerald-400 border-emerald-500/30 bg-emerald-500/10">
              <Database className="w-3.5 h-3.5" />
              {isFa
                ? `${bpmnAnalytics.active_source_rows.toLocaleString("fa-IR")} از ${bpmnAnalytics.total_source_rows.toLocaleString("fa-IR")} رکورد (SQL)`
                : `${bpmnAnalytics.active_source_rows.toLocaleString()} / ${bpmnAnalytics.total_source_rows.toLocaleString()} rows`}
            </span>
          )}
          <span
            className="px-2 py-1 rounded-md border font-semibold flex items-center gap-1"
            style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
          >
            <Inbox className="w-3.5 h-3.5 text-blue-500" />
            {isFa ? `در کارتابل: ${totalPendingRequests.toLocaleString("fa-IR")}` : `Pending: ${totalPendingRequests}`}
          </span>
          <span
            className="px-2 py-1 rounded-md border font-semibold flex items-center gap-1"
            style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
          >
            <Clock className="w-3.5 h-3.5 text-amber-500" />
            {isFa ? `میانگین انتظار: ${overallAvgWaitHours} ساعت` : `Avg Wait: ${overallAvgWaitHours}h`}
          </span>
          {bottleneckStep && (
            <button
              type="button"
              onClick={() => {
                setSelectedStepKey(bottleneckStep.stepKey);
                setDrillOffset(0);
              }}
              className="px-2 py-1 rounded-md border border-red-500/40 bg-red-500/10 text-red-500 font-bold flex items-center gap-1 hover:bg-red-500/20"
            >
              <AlertTriangle className="w-3.5 h-3.5" />
              {isFa
                ? `گلوگاه: ${bottleneckStep.stepLabel} (${bottleneckStep.avgWaitHours} س)`
                : `Bottleneck: ${bottleneckStep.stepLabel} (${bottleneckStep.avgWaitHours}h)`}
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {availableCols.length > 0 && (
            <button
              type="button"
              onClick={() => setShowMapper((s) => !s)}
              className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold transition ${
                showMapper ? "bg-blue-500/15 border-blue-500/50 text-blue-500" : ""
              }`}
              style={showMapper ? undefined : { borderColor: activeThemeTokens.border }}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              {isFa ? "ستون‌ها" : "Columns"}
            </button>
          )}

          <button
            type="button"
            onClick={() => setHeatmapEnabled((v) => !v)}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-semibold transition ${
              heatmapEnabled ? "bg-rose-500/15 border-rose-500/50 text-rose-500" : ""
            }`}
            style={heatmapEnabled ? undefined : { borderColor: activeThemeTokens.border }}
          >
            <Flame className="w-3.5 h-3.5" />
            {isFa ? "نقشه حرارتی" : "Heatmap"}
          </button>

          {heatmapEnabled && (
            <select
              aria-label={isFa ? "معیار نقشه حرارتی" : "Heatmap Metric"}
              value={heatmapMetric}
              onChange={(e) => setHeatmapMetric(e.target.value as BpmnHeatmapMetric)}
              className="px-2 py-1 rounded-md border text-[11px] font-medium"
              style={{
                background: activeThemeTokens.surface,
                color: activeThemeTokens.text,
                borderColor: activeThemeTokens.border,
              }}
            >
              <option value="avg_wait">{isFa ? "رنگ‌آمیزی: میانگین انتظار" : "Color: Avg Wait"}</option>
              <option value="p90_wait">{isFa ? "رنگ‌آمیزی: صدک ۹۰ انتظار (P90)" : "Color: P90 Wait"}</option>
              <option value="max_wait">{isFa ? "رنگ‌آمیزی: حداکثر انتظار" : "Color: Max Wait"}</option>
              <option value="pending_count">{isFa ? "رنگ‌آمیزی: تعداد درگردش / کارتابل" : "Color: Active Count"}</option>
              <option value="rework_rate">{isFa ? "رنگ‌آمیزی: نرخ دوباره‌کاری (%)" : "Color: Rework %"}</option>
              <option value="sla_breach_pct">{isFa ? "رنگ‌آمیزی: خارج از استاندارد (%)" : "Color: Breach %"}</option>
              <option value="bottleneck_score">{isFa ? "رنگ‌آمیزی: امتیاز گلوگاه ۶بعدی" : "Color: 6-Cat Bottleneck"}</option>
            </select>
          )}

          {!isImageOverlayMode && (
            <div className="flex items-center gap-1">
              <input
                value={highlightedObjectId}
                onChange={(e) => {
                  setHighlightedObjectId(e.target.value);
                  if (!e.target.value.trim()) setHighlightedPathSteps([]);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleHighlightObjectPath(highlightedObjectId);
                }}
                placeholder={isFa ? "ردیابی object_id..." : "Trace object_id..."}
                className="px-2 py-1 rounded-md border text-[11px] bg-transparent w-28"
                style={{ borderColor: activeThemeTokens.border }}
              />
              {highlightedObjectId && (
                <button
                  type="button"
                  disabled={loadingObjectPath}
                  onClick={() =>
                    highlightedPathSteps.length > 0
                      ? (setHighlightedObjectId(""), setHighlightedPathSteps([]))
                      : handleHighlightObjectPath(highlightedObjectId)
                  }
                  className="px-2 py-1 rounded-md border border-cyan-500/40 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400 text-[10px] font-semibold"
                >
                  {loadingObjectPath ? "..." : highlightedPathSteps.length > 0 ? (isFa ? "پاک" : "Clear") : (isFa ? "مسیر" : "Trace")}
                </button>
              )}
            </div>
          )}

          {!publicShareToken && (
            <button
              type="button"
              disabled={openingStudio}
              onClick={handleOpenInStudio}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-blue-500/40 text-blue-600 dark:text-blue-400 text-[11px] font-semibold hover:bg-blue-500/10 disabled:opacity-50"
            >
              <PenTool className="w-3.5 h-3.5" />
              {openingStudio
                ? "..."
                : isImageOverlayMode
                ? isFa ? "ویرایش نواحی در استودیو" : "Edit Hotspots"
                : isFa ? "ویرایش در استودیو BPMN" : "Open in Studio"}
            </button>
          )}

          {datasetId && !publicShareToken && !isImageOverlayMode && (
            <>
              <button
                type="button"
                onClick={() => setShowFormulaPanel((s) => !s)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold transition ${
                  showFormulaPanel ? "bg-violet-500/15 border-violet-500/50 text-violet-500" : ""
                }`}
                style={showFormulaPanel ? undefined : { borderColor: activeThemeTokens.border }}
              >
                <Sparkles className="w-3.5 h-3.5" />
                {isFa ? "فرمول گلوگاه" : "Bottleneck Rule"}
              </button>

              <button
                type="button"
                onClick={() => setDragMode((d) => !d)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold transition ${
                  dragMode ? "bg-emerald-500/15 border-emerald-500/50 text-emerald-500" : ""
                }`}
                style={dragMode ? undefined : { borderColor: activeThemeTokens.border }}
              >
                <Move className="w-3.5 h-3.5" />
                {isFa ? (dragMode ? "چیدمان فعال" : "جابه‌جایی گام") : "Drag Nodes"}
              </button>

              {positionHistory.length > 0 && (
                <button
                  type="button"
                  onClick={handleUndoLayout}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold hover:bg-amber-500/10"
                  style={{ borderColor: activeThemeTokens.border }}
                >
                  <Undo2 className="w-3 h-3" />
                  {isFa ? "واگرد" : "Undo"}
                </button>
              )}

              {layoutDirty && (
                <button
                  type="button"
                  disabled={savingLayout}
                  onClick={() => handleSaveLayout(false)}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-emerald-600 text-white text-[11px] font-semibold hover:bg-emerald-700 disabled:opacity-50"
                >
                  <Save className="w-3 h-3" />
                  {isFa ? "ذخیره چیدمان" : "Save Layout"}
                </button>
              )}

              {Object.keys(customPositions).length > 0 && (
                <button
                  type="button"
                  disabled={savingLayout}
                  onClick={() => handleSaveLayout(true)}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-semibold hover:bg-red-500/10"
                  style={{ borderColor: activeThemeTokens.border }}
                >
                  <RotateCcw className="w-3 h-3" />
                </button>
              )}
            </>
          )}

          <div className="flex items-center border rounded-md overflow-hidden" style={{ borderColor: activeThemeTokens.border }}>
            <button type="button" onClick={() => setZoom((z) => Math.max(0.65, Math.round((z - 0.15) * 100) / 100))} className="p-1 hover:bg-blue-500/10" title="Zoom Out">
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <button type="button" onClick={() => setZoom(1)} className="px-1.5 text-[10px] font-semibold hover:bg-blue-500/10" title="Fit">
              <Maximize2 className="w-3 h-3" />
            </button>
            <button type="button" onClick={() => setZoom((z) => Math.min(1.8, Math.round((z + 0.15) * 100) / 100))} className="p-1 hover:bg-blue-500/10" title="Zoom In">
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {renderFieldMapperPanel()}

      {showFormulaPanel && datasetId && (
        <div
          className="p-3 rounded-lg border space-y-2.5 shrink-0 text-[11px]"
          style={{ borderColor: activeThemeTokens.border, backgroundColor: activeThemeTokens.surface }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-bold text-violet-500">
              {isFa ? "تنظیم فرمول و آستانه تشخیص گلوگاه فرآیندی" : "Custom Bottleneck Formula Builder"}
            </span>
            <div className="flex flex-wrap gap-1.5">
              <input
                value={ruleName}
                onChange={(e) => setRuleName(e.target.value)}
                className="px-2 py-1 rounded border bg-transparent text-[11px]"
                style={{ borderColor: activeThemeTokens.border }}
              />
              <label className="flex items-center gap-1">
                <span>{isFa ? "آستانه امتیاز:" : "Threshold:"}</span>
                <input
                  type="number"
                  min={10}
                  max={95}
                  value={ruleThreshold}
                  onChange={(e) => setRuleThreshold(Number(e.target.value) || 60)}
                  className="w-16 px-1.5 py-1 rounded border bg-transparent text-[11px]"
                  style={{ borderColor: activeThemeTokens.border }}
                />
              </label>
            </div>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
            {[
              { k: "avg_wait", label: isFa ? "میانگین انتظار" : "Avg Wait" },
              { k: "max_wait", label: isFa ? "حداکثر انتظار" : "Max Wait" },
              { k: "pending_count", label: isFa ? "مانده کارتابل" : "Pending" },
              { k: "overdue_ratio", label: isFa ? "نرخ نقض SLA" : "SLA Breach" },
              { k: "rework_rate", label: isFa ? "نرخ دوباره‌کاری" : "Rework" },
              { k: "volume_share", label: isFa ? "سهم حجم" : "Volume" },
            ].map((item) => (
              <label key={item.k} className="space-y-1">
                <span className="block text-[10px]" style={{ color: activeThemeTokens.muted_text }}>
                  {item.label} ({Math.round((ruleWeights[item.k] ?? 0) * 100)}%)
                </span>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={ruleWeights[item.k] ?? 0}
                  onChange={(e) => setRuleWeights((prev) => ({ ...prev, [item.k]: Number(e.target.value) }))}
                  className="w-full"
                />
              </label>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowFormulaPanel(false)}
              className="px-2.5 py-1 rounded border text-[11px]"
              style={{ borderColor: activeThemeTokens.border }}
            >
              {isFa ? "انصراف" : "Cancel"}
            </button>
            <button
              type="button"
              disabled={savingRule}
              onClick={handleSaveBottleneckRule}
              className="px-3 py-1 rounded bg-violet-600 text-white font-semibold hover:bg-violet-700 disabled:opacity-50"
            >
              {savingRule ? "..." : isFa ? "ذخیره و محاسبه مجدد گلوگاه" : "Save & Recalculate"}
            </button>
          </div>
        </div>
      )}

      {/* Interactive Canvas Container (Preserved Image Hotspot Mode OR BPMN SVG Mode) */}
      <div
        ref={canvasContainerRef}
        className="flex-1 min-h-0 relative rounded-xl border overflow-auto"
        style={{
          borderColor: activeThemeTokens.border,
          backgroundColor: isDark ? "rgba(15, 23, 42, 0.55)" : "rgba(248, 250, 252, 0.85)",
          backgroundImage: `radial-gradient(${isDark ? "rgba(148,163,184,0.16)" : "rgba(100,116,139,0.16)"} 1px, transparent 1px)`,
          backgroundSize: "18px 18px",
        }}
      >
        {isImageOverlayMode ? (
          /* ---------------- PRESERVED ORIGINAL IMAGE + INTERACTIVE HOTSPOT OVERLAY ---------------- */
          <div className="min-w-full min-h-full flex flex-col items-center justify-center p-3 gap-2">
            {overlayImageBlobUrl ? (
              <div
                dir="ltr"
                className="relative inline-block shadow-md rounded-lg overflow-hidden border"
                style={{
                  borderColor: activeThemeTokens.border,
                  width: `${Math.round(920 * zoom)}px`,
                  maxWidth: "none",
                }}
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={overlayImageBlobUrl}
                  alt={activeProcess || "BPMN Image Overlay"}
                  className="w-full h-auto block select-none"
                  draggable={false}
                />

                {imageRegions.map((reg) => {
                  const mappedName = reg.step_name || reg.mapped_step_name || reg.label;
                  const st = stepMetricsByNormKey.get(normalizeBpmnText(mappedName));
                  const pal = heatmapEnabled && st
                    ? getHeatPalette(st.heatRatio, isDark)
                    : {
                        stroke: "#2563eb",
                        fill: "rgba(37,99,235,0.12)",
                        glow: "transparent",
                        badgeBg: "#2563eb",
                        badgeText: "#ffffff",
                      };
                  const bx = reg.badge_anchor?.x_pct ?? reg.x_pct + reg.w_pct;
                  const by = reg.badge_anchor?.y_pct ?? reg.y_pct;
                  const isHov = hoveredStepId === mappedName;

                  return (
                    <React.Fragment key={reg.id}>
                      <div
                        role="button"
                        tabIndex={0}
                        onClick={() => {
                          setHoveredStepId(null);
                          setHoveredAnchor(null);
                          setSelectedStepKey(st ? st.stepKey : mappedName);
                          setDrillOffset(0);
                        }}
                        onMouseEnter={(e) => {
                          setHoveredStepId(mappedName);
                          setHoveredAnchor({ stepId: mappedName, clientX: e.clientX, clientY: e.clientY });
                        }}
                        onMouseMove={(e) => {
                          setHoveredAnchor({ stepId: mappedName, clientX: e.clientX, clientY: e.clientY });
                        }}
                        onMouseLeave={() => {
                          setHoveredStepId((cur) => (cur === mappedName ? null : cur));
                          setHoveredAnchor((cur) => (cur?.stepId === mappedName ? null : cur));
                        }}
                        style={{
                          position: "absolute",
                          left: `${reg.x_pct}%`,
                          top: `${reg.y_pct}%`,
                          width: `${reg.w_pct}%`,
                          height: `${reg.h_pct}%`,
                          borderRadius: reg.shape === "circle" ? "9999px" : "8px",
                          border: `${isHov || st?.isBottleneck ? 3 : 2}px solid ${pal.stroke}`,
                          background: isHov ? pal.fill : "rgba(37, 99, 235, 0.06)",
                          boxShadow: st?.isBottleneck ? `0 0 12px ${pal.glow}` : undefined,
                          cursor: "pointer",
                          transition: "all 0.15s ease",
                        }}
                        title={mappedName}
                      />

                      {/* Live KPI Badge anchored cleanly to hotspot */}
                      <div
                        onClick={() => {
                          setSelectedStepKey(st ? st.stepKey : mappedName);
                          setDrillOffset(0);
                        }}
                        style={{
                          position: "absolute",
                          left: `${bx}%`,
                          top: `${by}%`,
                          transform: "translate(-50%, -50%)",
                          backgroundColor: st?.isBottleneck ? "#ef4444" : activeThemeTokens.card_bg,
                          color: st?.isBottleneck ? "#ffffff" : activeThemeTokens.text,
                          borderColor: pal.stroke,
                        }}
                        className="px-1.5 py-0.5 rounded-md border shadow text-[9.5px] font-bold whitespace-nowrap cursor-pointer z-10 flex items-center gap-1"
                      >
                        <span>{(st?.pendingCount ?? 0).toLocaleString(isFa ? "fa-IR" : "en-US")}</span>
                        <span className="opacity-70">·</span>
                        <span>{st?.avgWaitHours ?? 0}س</span>
                      </div>
                    </React.Fragment>
                  );
                })}
              </div>
            ) : (
              <div className="p-6 text-center opacity-70 flex items-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>{isFa ? "در حال بارگذاری تصویر اصلی BPMN..." : "Loading preserved BPMN image..."}</span>
              </div>
            )}

            {imageRegions.length === 0 && (
              <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 text-[11px] flex flex-wrap items-center gap-2">
                <span>
                  {isFa
                    ? "هنوز ناحیه قابل کلیکی روی این تصویر تعریف نشده است. برای کلیک‌پذیر کردن گام‌ها روی تصویر:"
                    : "No hotspot regions defined yet:"}
                </span>
                {!publicShareToken && (
                  <button
                    type="button"
                    onClick={handleOpenInStudio}
                    className="px-2 py-0.5 rounded bg-violet-600 text-white font-semibold"
                  >
                    {isFa ? "تنظیم نواحی در استودیو" : "Define Regions in Studio"}
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          /* ---------------- AUTHORITATIVE / AUTO BPMN SVG CANVAS ---------------- */
          <div
            dir="ltr"
            className="min-w-full min-h-full flex items-center justify-center p-2"
            style={{ width: `${Math.round(bounds.width * zoom)}px`, height: `${Math.max(260, Math.round(bounds.height * zoom))}px` }}
          >
            <svg
              ref={svgRef}
              viewBox={`${bounds.minX} ${bounds.minY} ${bounds.width} ${bounds.height}`}
              className="w-full h-full select-none"
              style={{ fontFamily: "Vazirmatn, Inter, sans-serif" }}
              onPointerMove={(e) => {
                const d = dragStateRef.current;
                if (!d || !svgRef.current) return;
                const rect = svgRef.current.getBoundingClientRect();
                const scaleX = rect.width > 0 ? bounds.width / rect.width : 1;
                const scaleY = rect.height > 0 ? bounds.height / rect.height : 1;
                const dx = (e.clientX - d.startClientX) * scaleX;
                const dy = (e.clientY - d.startClientY) * scaleY;
                if (Math.hypot(e.clientX - d.startClientX, e.clientY - d.startClientY) >= 5) {
                  d.moved = true;
                  suppressClickRef.current = true;
                }
                if (d.moved) {
                  setCustomPositions((prev) => ({
                    ...prev,
                    [d.nodeId]: { x: Math.round(d.origX + dx), y: Math.round(d.origY + dy) },
                  }));
                  setLayoutDirty(true);
                }
              }}
              onPointerUp={() => {
                dragStateRef.current = null;
                setTimeout(() => {
                  suppressClickRef.current = false;
                }, 30);
              }}
              onPointerLeave={() => {
                dragStateRef.current = null;
              }}
            >
              <defs>
                <filter id="bpmnHeatGlow" x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur stdDeviation="11" result="blur" />
                  <feMerge>
                    <feMergeNode in="blur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
                <marker id="bpmnArrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                  <path d="M 0 1 L 8 4.5 L 0 8 z" fill={isDark ? "#94a3b8" : "#64748b"} />
                </marker>
                <marker id="bpmnArrowHot" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                  <path d="M 0 1 L 8 4.5 L 0 8 z" fill="#ef4444" />
                </marker>
                <marker id="bpmnArrowWarm" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                  <path d="M 0 1 L 8 4.5 L 0 8 z" fill="#f97316" />
                </marker>
              </defs>

              {heatmapEnabled &&
                graph.nodes.map((node) => {
                  const st = stepMap[node.id];
                  if (!st || st.totalCount === 0) return null;
                  const pal = getHeatPalette(st.heatRatio, isDark);
                  return (
                    <ellipse
                      key={`heat-${node.id}`}
                      cx={node.x + node.width / 2}
                      cy={node.y + node.height / 2}
                      rx={node.width * 0.66}
                      ry={node.height * 0.72}
                      fill={pal.glow}
                      opacity={0.3 + st.heatRatio * 0.55}
                      filter="url(#bpmnHeatGlow)"
                    />
                  );
                })}

              {graph.edges.map((edge) => {
                const src = graph.nodes.find((n) => n.id === edge.source);
                const dst = graph.nodes.find((n) => n.id === edge.target);
                if (!src || !dst) return null;
                const { path, midX, midY } = getEdgePath(src, dst);
                const dstStats = stepMap[dst.id];
                const srcStats = stepMap[src.id];
                const edgeHeat = Math.max(dstStats?.heatRatio || 0, (srcStats?.heatRatio || 0) * 0.75);
                const isHot = heatmapEnabled && edgeHeat >= 0.75;
                const isWarm = heatmapEnabled && !isHot && edgeHeat >= 0.45;
                const tType = edge.transitionType || "normal";
                const isPathEdge =
                  highlightedPathSteps.length > 1 &&
                  highlightedPathSteps.some(
                    (s, i) =>
                      i < highlightedPathSteps.length - 1 &&
                      normalizeBpmnText(s) === normalizeBpmnText(src.stepKey || src.label) &&
                      normalizeBpmnText(highlightedPathSteps[i + 1]) === normalizeBpmnText(dst.stepKey || dst.label)
                  );
                const strokeColor = isPathEdge
                  ? "#06b6d4"
                  : tType === "self_loop"
                  ? "#e11d48"
                  : tType === "backtrack" || tType === "revisit"
                  ? "#d97706"
                  : tType === "conditional"
                  ? "#0891b2"
                  : isHot
                  ? "#ef4444"
                  : isWarm
                  ? "#f97316"
                  : isDark
                  ? "#64748b"
                  : "#94a3b8";
                const marker = isHot ? "url(#bpmnArrowHot)" : isWarm ? "url(#bpmnArrowWarm)" : "url(#bpmnArrow)";
                const dashArray = tType === "self_loop" || tType === "backtrack" || tType === "revisit" || tType === "conditional" ? "5 4" : undefined;

                return (
                  <g key={edge.id} onClick={() => setSelectedTransition(edge)} className="cursor-pointer">
                    {(heatmapEnabled && edgeHeat > 0.2) || isPathEdge ? (
                      <path
                        d={path}
                        fill="none"
                        stroke={strokeColor}
                        strokeWidth={isPathEdge ? 10 : 6 + edgeHeat * 7}
                        opacity={isPathEdge ? 0.35 : 0.18 + edgeHeat * 0.22}
                        strokeLinecap="round"
                      />
                    ) : null}
                    <path
                      d={path}
                      fill="none"
                      stroke={strokeColor}
                      strokeWidth={isPathEdge ? 3.2 : isHot ? 2.6 : 2}
                      strokeDasharray={dashArray}
                      markerEnd={marker}
                    />
                    {edge.label && (
                      <g>
                        <rect
                          x={midX - 36}
                          y={midY - 10}
                          width={72}
                          height={18}
                          rx={4}
                          fill={isDark ? "#0f172a" : "#ffffff"}
                          stroke={isPathEdge ? "#06b6d4" : activeThemeTokens.border}
                          strokeWidth={isPathEdge ? 1.5 : 0.8}
                        />
                        <text
                          x={midX}
                          y={midY + 2}
                          textAnchor="middle"
                          fontSize={9.5}
                          fontWeight={600}
                          fill={activeThemeTokens.text}
                        >
                          {edge.label}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}

              {graph.nodes.map((node) => {
                if (node.type === "startEvent" || node.type === "intermediateEvent" || node.type === "endEvent") {
                  const cx = node.x + node.width / 2;
                  const cy = node.y + node.height / 2;
                  const r = Math.min(node.width, node.height) / 2;
                  const isStart = node.type === "startEvent";
                  const isInter = node.type === "intermediateEvent";
                  return (
                    <g key={node.id}>
                      <circle
                        cx={cx}
                        cy={cy}
                        r={r}
                        fill={
                          isStart
                            ? isDark ? "#064e3b" : "#d1fae5"
                            : isInter
                            ? isDark ? "#1e3a8a" : "#dbeafe"
                            : isDark ? "#3b0764" : "#f1f5f9"
                        }
                        stroke={isStart ? "#10b981" : isInter ? "#3b82f6" : isDark ? "#cbd5e1" : "#334155"}
                        strokeWidth={isStart ? 2.5 : isInter ? 2 : 4}
                      />
                      {isInter && (
                        <circle
                          cx={cx}
                          cy={cy}
                          r={Math.max(4, r - 4)}
                          fill="none"
                          stroke="#3b82f6"
                          strokeWidth={1.5}
                        />
                      )}
                      <text
                        x={cx}
                        y={cy + r + 14}
                        textAnchor="middle"
                        fontSize={10}
                        fontWeight={700}
                        fill={activeThemeTokens.text}
                      >
                        {node.label}
                      </text>
                    </g>
                  );
                }

                if (node.type === "exclusiveGateway" || node.type === "parallelGateway") {
                  const cx = node.x + node.width / 2;
                  const cy = node.y + node.height / 2;
                  const hw = node.width / 2;
                  const hh = node.height / 2;
                  return (
                    <g key={node.id}>
                      <polygon
                        points={`${cx},${cy - hh} ${cx + hw},${cy} ${cx},${cy + hh} ${cx - hw},${cy}`}
                        fill={isDark ? "#1e293b" : "#fef3c7"}
                        stroke="#f59e0b"
                        strokeWidth={2}
                      />
                      <text x={cx} y={cy + 5} textAnchor="middle" fontSize={17} fontWeight={800} fill="#d97706">
                        {node.type === "parallelGateway" ? "+" : "×"}
                      </text>
                      <text
                        x={cx}
                        y={cy - hh - 7}
                        textAnchor="middle"
                        fontSize={9.5}
                        fontWeight={600}
                        fill={activeThemeTokens.muted_text}
                      >
                        {node.label}
                      </text>
                    </g>
                  );
                }

                const st = stepMap[node.id];
                const isPathNode =
                  highlightedPathSteps.length > 0 &&
                  highlightedPathSteps.some((s) => normalizeBpmnText(s) === normalizeBpmnText(node.stepKey || node.label));
                const isDimmed = highlightedPathSteps.length > 0 && !isPathNode;
                const pal = heatmapEnabled && st
                  ? getHeatPalette(st.heatRatio, isDark)
                  : {
                      stroke: activeThemeTokens.primary,
                      fill: activeThemeTokens.card_bg,
                      glow: "transparent",
                      badgeBg: "rgba(37, 99, 235, 0.12)",
                      badgeText: activeThemeTokens.primary,
                    };
                const isHovered = hoveredStepId === node.id;

                return (
                  <g
                    key={node.id}
                    opacity={isDimmed ? 0.32 : 1}
                    onPointerDown={(e) => {
                      if (!dragMode) return;
                      e.stopPropagation();
                      pushLayoutSnapshot();
                      dragStateRef.current = {
                        nodeId: node.id,
                        startClientX: e.clientX,
                        startClientY: e.clientY,
                        origX: node.x,
                        origY: node.y,
                        moved: false,
                      };
                    }}
                    onClick={() => {
                      if (suppressClickRef.current) return;
                      setHoveredStepId(null);
                      setHoveredAnchor(null);
                      if (st) {
                        setSelectedStepKey(st.stepKey);
                        setDrillOffset(0);
                      } else {
                        setSelectedStepKey(node.stepKey || node.label);
                        setDrillOffset(0);
                      }
                    }}
                    onMouseEnter={(e) => {
                      setHoveredStepId(node.id);
                      setHoveredAnchor({ stepId: node.id, clientX: e.clientX, clientY: e.clientY });
                    }}
                    onMouseMove={(e) => {
                      setHoveredAnchor({ stepId: node.id, clientX: e.clientX, clientY: e.clientY });
                    }}
                    onMouseLeave={() => {
                      setHoveredStepId((cur) => (cur === node.id ? null : cur));
                      setHoveredAnchor((cur) => (cur?.stepId === node.id ? null : cur));
                    }}
                    className={dragMode ? "cursor-grab active:cursor-grabbing" : "cursor-pointer"}
                  >
                    <rect
                      x={node.x}
                      y={node.y}
                      width={node.width}
                      height={node.height}
                      rx={12}
                      fill={pal.fill}
                      stroke={isPathNode ? "#06b6d4" : pal.stroke}
                      strokeWidth={isPathNode ? 3.4 : isHovered || st?.isBottleneck ? 2.8 : 1.8}
                    />
                    <rect
                      x={node.x + 1}
                      y={node.y + 1}
                      width={node.width - 2}
                      height={6}
                      rx={4}
                      fill={pal.stroke}
                      opacity={0.85}
                    />

                    {st?.isBottleneck && (
                      <g>
                        <rect x={node.x + node.width - 54} y={node.y - 11} width={50} height={17} rx={8} fill="#ef4444" />
                        <text x={node.x + node.width - 29} y={node.y + 1} textAnchor="middle" fontSize={9} fontWeight={700} fill="#ffffff">
                          {isFa ? "گلوگاه" : "Bottleneck"}
                        </text>
                      </g>
                    )}

                    <foreignObject x={node.x + 6} y={node.y + 10} width={node.width - 12} height={node.height - 14}>
                      <div
                        dir={isFa ? "rtl" : "ltr"}
                        className="h-full flex flex-col justify-between px-1 py-0.5 text-center"
                        style={{ color: activeThemeTokens.text, fontFamily: "Vazirmatn, Inter, sans-serif" }}
                      >
                        <div className="text-[11px] font-bold leading-tight line-clamp-2">
                          {node.label}
                        </div>
                        <div className="flex items-center justify-center gap-1 flex-wrap mt-1">
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px] font-bold"
                            style={{
                              backgroundColor: isDark ? "rgba(15,23,42,0.75)" : "rgba(255,255,255,0.85)",
                              color: activeThemeTokens.text,
                            }}
                          >
                            {isFa
                              ? `${(st?.pendingCount ?? 0).toLocaleString("fa-IR")} درخواست`
                              : `${st?.pendingCount ?? 0} req`}
                          </span>
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px] font-bold"
                            style={{
                              backgroundColor: pal.badgeBg,
                              color: pal.badgeText,
                            }}
                          >
                            {isFa ? `${st?.avgWaitHours ?? 0} س` : `${st?.avgWaitHours ?? 0}h`}
                          </span>
                        </div>
                      </div>
                    </foreignObject>
                  </g>
                );
              })}
            </svg>
          </div>
        )}

        {/* Viewport-Clamped Element-Local Hover Tooltip (NEVER pinned in a fixed corner!) */}
        {hoveredStepMetrics && computedCanvasTooltipPos && (
          <div
            dir={isFa ? "rtl" : "ltr"}
            className="absolute z-20 p-3 rounded-xl border shadow-xl text-[11px] w-[278px] pointer-events-none"
            style={{
              left: `${computedCanvasTooltipPos.left}px`,
              top: `${computedCanvasTooltipPos.top}px`,
              backgroundColor: activeThemeTokens.card_bg,
              borderColor: activeThemeTokens.border,
              color: activeThemeTokens.text,
            }}
          >
            <div className="flex items-center justify-between gap-2 mb-1.5 pb-1 border-b" style={{ borderColor: activeThemeTokens.border }}>
              <span className="font-bold truncate">{hoveredStepMetrics.stepLabel}</span>
              {hoveredStepMetrics.isBottleneck && (
                <span className="px-1.5 py-0.5 rounded bg-red-500/15 text-red-500 text-[9px] font-bold shrink-0">
                  {isFa ? "گلوگاه" : "Bottleneck"}
                </span>
              )}
            </div>
            <div className="grid grid-cols-2 gap-x-2 gap-y-1 text-[10px]">
              <div>{isFa ? "۱. کل رویداد / شیء:" : "1. Total:"} <b>{hoveredStepMetrics.totalCount.toLocaleString(isFa ? "fa-IR" : "en-US")} / {hoveredStepMetrics.objectCount.toLocaleString(isFa ? "fa-IR" : "en-US")}</b></div>
              <div>{isFa ? "۲. مانده درگردش:" : "2. Active:"} <b>{hoveredStepMetrics.pendingCount.toLocaleString(isFa ? "fa-IR" : "en-US")}</b></div>
              <div>{isFa ? "۳. خاتمه‌یافته:" : "3. Completed:"} <b>{hoveredStepMetrics.completedCount.toLocaleString(isFa ? "fa-IR" : "en-US")}</b></div>
              <div>{isFa ? "۴. میانگین / میانه:" : "4. Avg / Med:"} <b>{hoveredStepMetrics.avgWaitHours} / {hoveredStepMetrics.medianWaitHours ?? "—"} س</b></div>
              <div>{isFa ? "۵. P90 انتظار:" : "5. P90 Wait:"} <b>{hoveredStepMetrics.p90WaitHours ?? "—"} س</b></div>
              <div>{isFa ? "۶. حداکثر انتظار:" : "6. Max Wait:"} <b>{hoveredStepMetrics.maxWaitHours} س</b></div>
              <div>{isFa ? "۷. استاندارد SLA:" : "7. SLA Limit:"} <b>{hoveredStepMetrics.slaHours != null ? `${hoveredStepMetrics.slaHours} س` : (isFa ? "نامشخص" : "None")}</b></div>
              <div>{isFa ? "۸. نقض SLA:" : "8. SLA Breach:"} <b className={hoveredStepMetrics.overdueCount > 0 ? "text-red-500" : ""}>{hoveredStepMetrics.slaBreachPct != null ? `${hoveredStepMetrics.overdueCount} (${hoveredStepMetrics.slaBreachPct}%)` : (isFa ? "— (بدون استاندارد)" : "N/A")}</b></div>
              <div>{isFa ? "۹. دوباره‌کاری:" : "9. Rework:"} <b>{hoveredStepMetrics.reworkCount} ({hoveredStepMetrics.reworkRate}%)</b></div>
              <div>{isFa ? "۱۰. افراد کارتابل:" : "10. Assignees:"} <b>{hoveredStepMetrics.assigneeCount}</b></div>
              <div className="col-span-2 pt-0.5 flex items-center justify-between">
                <span>{isFa ? "۱۱. امتیاز گلوگاه:" : "11. Bottleneck Score:"}</span>
                <b className={hoveredStepMetrics.isBottleneck ? "text-red-500" : "text-amber-500"}>
                  {hoveredStepMetrics.bottleneckScore} / 100
                </b>
              </div>
            </div>
            <div className="mt-1.5 pt-1 border-t text-[10px] font-semibold text-blue-500" style={{ borderColor: activeThemeTokens.border }}>
              {dragMode
                ? isFa ? "در حالت جابه‌جایی هستید؛ گام را بکشید" : "Drag to reposition node"
                : isFa ? "کلیک = سطح ۳ (نمودار ماهانه و کارتابل پرونده‌ها)" : "Click = Level 3 (Monthly Chart & Cartable)"}
            </div>
          </div>
        )}
      </div>

      {/* Bottom Heatmap Legend & Drill-Down Hint */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] shrink-0" style={{ color: activeThemeTokens.muted_text }}>
        {heatmapEnabled ? (
          <div className="flex items-center gap-2">
            <span className="font-semibold">{isFa ? "نقشه حرارتی معیار انتخابی:" : "Metric Heatmap:"}</span>
            <span>{minMetricValue}</span>
            <div
              className="w-28 h-2 rounded-full"
              style={{ background: "linear-gradient(90deg, #10b981 0%, #f59e0b 45%, #f97316 72%, #ef4444 100%)" }}
            />
            <span className="font-bold text-red-500">
              {maxMetricValue} {isFa ? "(گلوگاه)" : "(Hot)"}
            </span>
          </div>
        ) : (
          <span />
        )}
        <span>
          {isFa
            ? "💡 برای ورود به سطح ۳ (جزئیات گام، نمودار روند ماهانه و کارتابل)، روی هر گام کلیک کنید."
            : "💡 Click any step node/hotspot to enter Level 3 (Step Monthly Usage & Cartable)."}
        </span>
      </div>
    </div>
  );
}
